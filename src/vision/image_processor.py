from io import BytesIO
from typing import Optional, Tuple
import base64

import httpx
from PIL import Image
from google import genai
from google.genai import types as genai_types

from src.utils.logger import get_logger
from src.config.settings import get_settings
from src.config.provider_policy import assert_gemini_image_edit_model, assert_provider

logger = get_logger(__name__)


class ImageProcessor:
    """
    Encapsula a lógica de processamento de imagem usando a API do Google Gemini.
    Responsável por analisar e editar imagens com base em prompts de texto.
    """

    def __init__(self):
        logger.info("Inicializando ImageProcessor com motor Gemini.")
        assert_provider("image_edit", "gemini", component="ImageProcessor")

        # --- Configuração do Gemini ---
        settings = get_settings()
        google_api_key = settings.GOOGLE_IMAGE_API_KEY
        if not google_api_key:
            raise ValueError("A variável de ambiente GOOGLE_IMAGE_API_KEY não foi definida.")
        self.image_edit_model = settings.GEMINI_IMAGE_EDIT_MODEL
        assert_gemini_image_edit_model(self.image_edit_model, component="ImageProcessor")
        self.client = genai.Client(api_key=google_api_key)

    @staticmethod
    def _inline_data_to_image(inline) -> Optional[Image.Image]:
        data = getattr(inline, "data", None)
        if not data:
            return None
        if isinstance(data, str):
            try:
                data = base64.b64decode(data)
            except Exception:
                return None
        try:
            return Image.open(BytesIO(data))
        except Exception:
            return None

    def analyze_image(self, image: Image.Image, prompt: str) -> str:
        """
        Método intencionalmente bloqueado para evitar uso de Gemini fora de edição.
        """
        raise RuntimeError(
            "Uso de Gemini restrito a image_edit (nano banana). "
            "Use o pipeline de OpenAI para análise de imagem textual."
        )

    def generate_preview(
        self,
        base_image_url: Optional[str] = None,
        edit_instruction: Optional[str] = None,
        product_description: Optional[str] = None,
        click_point: Optional[Tuple[int, int]] = None,
        image_bytes: Optional[bytes] = None,
        color_hex: Optional[str] = None,
        color_name: Optional[str] = None,
        reference_image_url: Optional[str] = None,
        reference_image_bytes: Optional[bytes] = None,
    ) -> Image.Image:
        """
        Usa o Gemini para editar uma imagem a partir de uma URL ou bytes fornecidos.

        Args:
            base_image_url: URL da imagem original (opcional quando image_bytes for fornecido).
            edit_instruction: A instrução de edição em linguagem natural (ex: "troque a cor da lingerie para vermelho").
            product_description: A descrição do produto a ser inserido (ex: "elástico preto com listras brancas").
            click_point: Reservado para futuras interações guiadas pelo usuário.
            image_bytes: Conteúdo bruto da imagem enviada pelo usuário (alternativo à URL).


        Returns:
            A imagem de preview gerada.
        """
        base_image: Image.Image
        if image_bytes:
            logger.info("Gerando prévia a partir de bytes enviados pelo usuário.")
            try:
                base_image = Image.open(BytesIO(image_bytes))
            except Exception as e:  # noqa: BLE001 - queremos o erro original no log
                logger.error("Falha ao carregar imagem enviada pelo usuário: %s", e)
                raise IOError("Não foi possível interpretar a imagem enviada.") from e
        elif base_image_url:
            logger.info(f"Baixando imagem base de: {base_image_url}")
            try:
                with httpx.Client(follow_redirects=True, timeout=30) as client:
                    response = client.get(base_image_url)
                    response.raise_for_status()
                    base_image = Image.open(BytesIO(response.content))
            except httpx.HTTPError as e:
                logger.error(f"Falha ao baixar a imagem de {base_image_url}: {e}")
                raise IOError(f"Não foi possível carregar a imagem de {base_image_url}") from e
        else:
            raise ValueError("É necessário fornecer 'image_bytes' ou 'base_image_url'.")

        instr = edit_instruction or "aplique o produto conforme descrição"
        desc = product_description or "aviamento selecionado"

        normalized_hex: Optional[str] = None
        color_reference: Optional[Image.Image] = None
        if color_hex:
            raw = str(color_hex).strip().lstrip("#")
            if len(raw) == 6:
                try:
                    _ = int(raw, 16)
                    rgb = tuple(int(raw[i : i + 2], 16) for i in (0, 2, 4))
                    # patch maior aumenta a atenção do modelo para a amostra
                    color_reference = Image.new("RGB", (256, 256), rgb)
                    normalized_hex = f"#{raw.upper()}"
                except ValueError:
                    logger.warning("Hex de cor inválido recebido: %s", color_hex)

        product_reference: Optional[Image.Image] = None
        if reference_image_bytes:
            try:
                product_reference = Image.open(BytesIO(reference_image_bytes))
            except Exception as exc:
                logger.warning("Falha ao carregar referência de produto a partir de bytes: %s", exc)
        elif reference_image_url:
            try:
                with httpx.Client(follow_redirects=True, timeout=30) as client:
                    response = client.get(reference_image_url)
                    response.raise_for_status()
                    product_reference = Image.open(BytesIO(response.content))
            except Exception as exc:
                logger.warning("Falha ao baixar imagem de referência do produto (%s): %s", reference_image_url, exc)

        ref_clause = ""
        if normalized_hex:
            ref_name = color_name or "cor solicitada"
            ref_clause = (
                f" Use a primeira imagem como AMOSTRA EXATA para '{ref_name}' (hex {normalized_hex}). "
                "A segunda imagem (quando presente) é o aviamento de referência. Compare textura, brilho e acabamento com ela. "
                "A última imagem é o produto do cliente a ser editado. Combine exatamente a amostra na superfície indicada."
            )

        full_prompt = f"""
        Tarefa: Edite a imagem do cliente de forma fotorealista e fiel.
        Instrução de Edição: {instr}.{ref_clause}

        Regras obrigatórias (siga à risca):
        - Preserve totalmente a composição original: enquadramento, fundo, iluminação, textura e costuras.
        - NÃO crie elementos novos e NÃO altere o design além do solicitado.
        - Edite apenas as regiões mencionadas na instrução (ex.: se a instrução disser "substituir alça da lingerie", edite SOMENTE as alças visíveis, mantendo as larguras, âncoras e ferragens iguais às originais; não mude renda, bojos, elástico do cós etc.).
        - Mantenha o material com aparência realista (brilho, microtextura, sombra de contato).
        - Se uma amostra de cor for fornecida, faça o match EXATO dessa cor na região alterada (sem variações criativas). Use a amostra como referência de matiz/saturação/luminosidade.
        - Se uma imagem de referência do aviamento for fornecida, copie o material/tecido presente nela (sua textura de cetim, brilho, comportamento) e aplique-o na área editada, sem apenas recolorir.
        - Mantenha a resolução e o tamanho da imagem de saída iguais aos da entrada. Retorne somente a imagem final (sem molduras, textos ou marca d'água).

        Contexto do produto: '{desc}'.
        """
        logger.info(
            "Gerando prévia com Gemini. hex=%s, tem_amostra=%s",
            normalized_hex,
            bool(color_reference),
        )

        # A ordem importa: primeiro a AMOSTRA, depois a imagem do produto
        request_parts = [full_prompt]
        if color_reference is not None:
            request_parts.append(color_reference)
        if product_reference is not None:
            request_parts.append(product_reference)
        request_parts.append(base_image)

        # Passamos a imagem(es) PIL para o modelo
        response = self.client.models.generate_content(
            model=self.image_edit_model,
            contents=request_parts,
            config=genai_types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
        )

        # --- Validação da Resposta do Gemini (robusta a variações do SDK) ---
        # Caminho 1: response.parts
        parts = getattr(response, "parts", None) or []
        for part in parts:
            inline = getattr(part, "inline_data", None)
            if inline:
                img = self._inline_data_to_image(inline)
                if img is not None:
                    return img

        # Caminho 2: response.candidates[0].content.parts
        candidates = getattr(response, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            cparts = getattr(content, "parts", None) or []
            for p in cparts:
                inline = getattr(p, "inline_data", None)
                if inline:
                    img = self._inline_data_to_image(inline)
                    if img is not None:
                        return img

        # Caminho 3: loga possíveis bloqueios por segurança para depuração
        try:
            cand0 = candidates[0] if candidates else None
            finish_reason = getattr(cand0, "finish_reason", None)
            safety = getattr(cand0, "safety_ratings", None)
            logger.error("Falha na geração da prévia: finish_reason=%s, safety=%s", finish_reason, safety)
        except Exception:
            pass

        raise ValueError(
            "O modelo de visão não retornou uma imagem (possível bloqueio de segurança ou instrução insuficiente)."
        )
