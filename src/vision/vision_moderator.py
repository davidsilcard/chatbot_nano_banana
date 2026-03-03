from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Optional, Tuple

from src.utils.logger import get_logger
from src.config.settings import get_settings
from src.config.provider_policy import assert_openai_chat_model, assert_provider

logger = get_logger(__name__)


@dataclass
class ModerationResult:
    blocked: bool
    reason: str | None = None
    raw: str | None = None


class VisionModerator:
    """
    Moderador simples que usa GPT para detectar presença de pessoa/corpo humano
    em imagens. Projetado para falhar de forma permissiva (não bloquear) caso a
    chave/serviço não estejam disponíveis.
    """

    def __init__(self) -> None:
        settings = get_settings()
        # Import tardio para evitar crash quando a lib não estiver instalada
        try:
            from openai import OpenAI  # type: ignore
        except Exception:  # pragma: no cover - ambiente sem openai
            self._client = None
            self._model_name = settings.OPENAI_VISION_MODERATION_MODEL
            self._enabled = False
            logger.warning("OpenAI SDK não disponível; moderação de imagens desativada.")
            return

        api_key = settings.OPENAI_API_KEY
        if not api_key:
            self._client = None
            self._model_name = settings.OPENAI_VISION_MODERATION_MODEL
            self._enabled = False
            logger.info("OPENAI_API_KEY ausente; moderação de imagens desativada.")
            return

        try:
            assert_provider("chat", "openai", component="VisionModerator")
            assert_openai_chat_model(settings.OPENAI_VISION_MODERATION_MODEL, component="VisionModerator")
            self._client = OpenAI(api_key=api_key)  # type: ignore
            self._model_name = settings.OPENAI_VISION_MODERATION_MODEL
            self._enabled = True
        except Exception as e:  # pragma: no cover
            self._client = None
            self._model_name = settings.OPENAI_VISION_MODERATION_MODEL
            self._enabled = False
            logger.warning("Falha ao inicializar cliente OpenAI para moderação: %s", e)

    def is_enabled(self) -> bool:
        return bool(self._enabled and self._client)

    def _build_content(self, image_url: Optional[str] = None, image_bytes: Optional[bytes] = None) -> list:
        parts = [
            {
                "type": "text",
                "text": (
                    "Analise a imagem e responda apenas com ALLOW ou BLOCK. "
                    "BLOCK quando houver uma pessoa, parte do corpo humano, nudez, lingerie em pessoa, pele exposta "
                    "ou qualquer traço de rosto/corpo. ALLOW quando for apenas produto/objeto."
                ),
            }
        ]
        if image_url:
            parts.append({"type": "image_url", "image_url": {"url": image_url}})
        elif image_bytes:
            b64 = base64.b64encode(image_bytes).decode("utf-8")
            parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        return parts

    def contains_person(
        self,
        *,
        image_url: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
    ) -> ModerationResult:
        if not self.is_enabled():
            return ModerationResult(blocked=False, reason="moderation_disabled")
        try:
            # Usamos chat.completions pela estabilidade do formato de visão
            resp = self._client.chat.completions.create(  # type: ignore[attr-defined]
                model=self._model_name,
                messages=[
                    {
                        "role": "system",
                        "content": "Você é um verificador de segurança. Sempre responda somente 'ALLOW' ou 'BLOCK'.",
                    },
                    {"role": "user", "content": self._build_content(image_url, image_bytes)},
                ],
                max_tokens=5,
            )
            content = (resp.choices[0].message.content or "").strip().upper()  # type: ignore[index]
            blocked = content.startswith("BLOCK")
            return ModerationResult(blocked=blocked, raw=content)
        except Exception as e:
            # Em qualquer erro, não bloquear para não quebrar o fluxo atual
            logger.warning("Falha na moderação de imagem: %s", e)
            return ModerationResult(blocked=False, reason=str(e))
