import json
from pydantic import BaseModel

from src.utils.logger import get_logger
from src.config.settings import get_settings
from src.config.provider_policy import assert_openai_chat_model, assert_provider

try:
    from openai import OpenAI
except Exception:  # pragma: no cover - depende do ambiente de runtime
    OpenAI = None  # type: ignore

logger = get_logger(__name__)


class LLMClient:
    """
    Cliente utilitário de LLM baseado em OpenAI.
    Mantido por compatibilidade com partes legadas da aplicação.
    """

    def __init__(self):
        settings = get_settings()
        api_key = settings.OPENAI_API_KEY
        if not api_key:
            raise ValueError("A variável de ambiente OPENAI_API_KEY não foi definida.")
        if OpenAI is None:
            raise ImportError("SDK OpenAI não disponível no ambiente.")
        assert_provider("chat", "openai", component="LLMClient")
        assert_openai_chat_model(settings.OPENAI_UTILITY_MODEL, component="LLMClient")

        self.client = OpenAI(api_key=api_key)
        self.model_name = settings.OPENAI_UTILITY_MODEL
        logger.info("LLMClient inicializado com OpenAI.")

    def generate_response(self, prompt: str) -> str:
        try:
            logger.debug("Enviando prompt para LLM (OpenAI): %s...", prompt[:200])
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            content = response.choices[0].message.content or ""
            return content.strip() or "Desculpe, não consegui processar sua solicitação no momento."
        except Exception as e:
            logger.error("Erro ao gerar resposta do LLM: %s", e)
            return "Desculpe, não consegui processar sua solicitação no momento."

    def generate_structured_response(self, prompt: str, pydantic_model: type[BaseModel]) -> BaseModel:
        try:
            schema_json = json.dumps(pydantic_model.model_json_schema(), ensure_ascii=False)
            structured_prompt = (
                "Responda APENAS em JSON válido seguindo exatamente o schema abaixo.\n"
                f"Schema:\n{schema_json}\n\n"
                f"Solicitação:\n{prompt}"
            )
            response = self.client.chat.completions.create(
                model=self.model_name,
                messages=[{"role": "user", "content": structured_prompt}],
                response_format={"type": "json_object"},
                temperature=0.0,
            )
            content = response.choices[0].message.content or "{}"
            return pydantic_model.model_validate_json(content)
        except Exception as e:
            logger.error("Erro ao gerar resposta estruturada do LLM: %s", e, exc_info=True)
            return pydantic_model.model_construct()
