from typing import List, Optional
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from src.utils.logger import get_logger
from src.config.settings import get_settings
from src.config.provider_policy import assert_openai_embedding_model, assert_provider

try:
    from openai import OpenAI
except Exception:  # pragma: no cover - depende do ambiente de runtime
    OpenAI = None  # type: ignore

logger = get_logger(__name__)

settings = get_settings()
_openai_client = None
_embedding_model = settings.OPENAI_EMBEDDING_MODEL
_embedding_dimension = int(settings.EMBEDDING_DIMENSION)

assert_provider("embeddings", "openai", component="EmbeddingService")
assert_openai_embedding_model(_embedding_model, component="EmbeddingService")

if settings.OPENAI_API_KEY:
    try:
        if OpenAI is None:
            logger.error("Embedding_service: SDK OpenAI não disponível.")
        else:
            _openai_client = OpenAI(api_key=settings.OPENAI_API_KEY)
            logger.info(
                "Embedding_service: Cliente OpenAI configurado com sucesso (model=%s, dim=%s).",
                _embedding_model,
                _embedding_dimension,
            )
    except Exception as cfg_err:
        logger.error("Embedding_service: Falha ao configurar OpenAI com OPENAI_API_KEY: %s", cfg_err)
else:
    logger.warning(
        "Embedding_service: OPENAI_API_KEY não encontrada no ambiente. As chamadas para embedding falharão."
    )


def generate_embedding(text: str) -> Optional[List[float]]:
    """
    Gera um embedding para o texto usando a API da OpenAI.
    Retorna None em caso de erro.
    """
    if not text or not _openai_client:
        return None

    @retry(
        reraise=False,
        stop=stop_after_attempt(3),
        wait=wait_exponential(min=1, max=10),
        retry=retry_if_exception_type(Exception),
    )
    def _call_embed(t: str):
        # Mantemos dimensão parametrizada para compatibilidade com pgvector existente.
        return _openai_client.embeddings.create(
            model=_embedding_model,
            input=t,
            dimensions=_embedding_dimension,
        )

    try:
        result = _call_embed(text)
        data = getattr(result, "data", None) or []
        if data and getattr(data[0], "embedding", None):
            return list(data[0].embedding)
        return None
    except Exception as e:
        logger.error(
            "Erro ao gerar embedding para o texto (início): '%s...' erro: %s",
            (text[:50] if text else ""),
            e,
        )
        return None
