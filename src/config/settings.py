from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Ambiente e debug
    APP_ENV: str = "development"  # valores típicos: development, staging, production
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # Segurança da API
    API_AUTH_ENABLED: bool = True
    API_AUTH_TOKEN: Optional[str] = None
    ENABLE_CONFIG_ENDPOINT: bool = False
    CORS_ALLOWED_ORIGINS: str = (
        "http://localhost,http://localhost:8000,http://localhost:5500,"
        "http://127.0.0.1,http://127.0.0.1:8000,http://127.0.0.1:5500"
    )

    # OpenAI (chat vendedor + embeddings)
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_CHAT_MODEL: str = "gpt-4o"
    OPENAI_CHAT_FRIENDLY_MODEL: str = "gpt-4o"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    OPENAI_UTILITY_MODEL: str = "gpt-4o-mini"
    OPENAI_VISION_MODERATION_MODEL: str = "gpt-4o-mini"

    # Google Gemini (somente visão/edição de imagem)
    GOOGLE_IMAGE_API_KEY: Optional[str] = None
    GEMINI_IMAGE_EDIT_MODEL: str = "gemini-2.5-flash-image-preview"

    # Observabilidade e tracing
    OBSERVABILITY_ENABLED: bool = True
    TRACE_SLOW_THRESHOLD_MS: int = 2500
    TRACE_EXPORT_JSONL_PATH: Optional[str] = None

    # Conectores de ferramentas (MCP)
    TOOL_CONNECTOR_MODE: str = "local"  # local | mcp
    MCP_PROXY_URL: Optional[str] = None
    MCP_REQUEST_TIMEOUT_SECONDS: int = 12
    MCP_PROXY_AUTH_TOKEN: Optional[str] = None

    # Banco de dados principal
    DB_NAME: str = "tramavision_pgvector"
    DB_USER: str = "admin"
    DB_PASSWORD: str = ""
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_SSLMODE: str = "require"  # use "prefer" apenas em dev local sem TLS

    # Usuário somente leitura para o agente
    DB_IA_USER: Optional[str] = None
    DB_IA_PASSWORD: Optional[str] = None

    # Pools/performances
    DB_POOL_MAX_SIZE: int = 5

    # Dimensão dos embeddings
    EMBEDDING_DIMENSION: int = 768

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    def parsed_cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
