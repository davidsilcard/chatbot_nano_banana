from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

Capability = Literal["chat", "embeddings", "image_edit"]
Provider = Literal["openai", "gemini"]

# Allowlists de modelos aprovados por capability.
ALLOWED_OPENAI_CHAT_MODELS: Final[set[str]] = {
    "gpt-4o",
    "gpt-4o-mini",
}
ALLOWED_OPENAI_EMBEDDING_MODELS: Final[set[str]] = {
    "text-embedding-3-small",
}
ALLOWED_GEMINI_IMAGE_EDIT_MODELS: Final[set[str]] = {
    "gemini-2.5-flash-image-preview",
}


@dataclass(frozen=True)
class ProviderPolicy:
    chat: Provider = "openai"
    embeddings: Provider = "openai"
    image_edit: Provider = "gemini"

    def expected_for(self, capability: Capability) -> Provider:
        return getattr(self, capability)


POLICY = ProviderPolicy()


def assert_provider(capability: Capability, provider: Provider, *, component: str) -> None:
    expected = POLICY.expected_for(capability)
    if provider != expected:
        raise RuntimeError(
            f"Provider policy violation em '{component}': capability='{capability}' "
            f"aceita somente '{expected}', recebido '{provider}'."
        )


def _assert_model_allowed(model_name: str, allowed: set[str], *, component: str, label: str) -> None:
    if model_name not in allowed:
        allowed_csv = ", ".join(sorted(allowed))
        raise RuntimeError(
            f"Provider policy violation em '{component}': {label}='{model_name}' "
            f"não permitido. Permitidos: [{allowed_csv}]."
        )


def assert_openai_chat_model(model_name: str, *, component: str) -> None:
    _assert_model_allowed(model_name, ALLOWED_OPENAI_CHAT_MODELS, component=component, label="openai_chat_model")


def assert_openai_embedding_model(model_name: str, *, component: str) -> None:
    _assert_model_allowed(
        model_name,
        ALLOWED_OPENAI_EMBEDDING_MODELS,
        component=component,
        label="openai_embedding_model",
    )


def assert_gemini_image_edit_model(model_name: str, *, component: str) -> None:
    _assert_model_allowed(
        model_name,
        ALLOWED_GEMINI_IMAGE_EDIT_MODELS,
        component=component,
        label="gemini_image_edit_model",
    )


def validate_runtime_provider_policy(
    *,
    openai_chat_model: str,
    openai_chat_friendly_model: str,
    openai_embedding_model: str,
    gemini_image_edit_model: str,
) -> None:
    # Fail-fast na inicialização da API.
    assert_provider("chat", "openai", component="LangChainAgent")
    assert_provider("embeddings", "openai", component="EmbeddingService")
    assert_provider("image_edit", "gemini", component="ImageProcessor")
    assert_openai_chat_model(openai_chat_model, component="ProviderPolicy")
    assert_openai_chat_model(openai_chat_friendly_model, component="ProviderPolicy")
    assert_openai_embedding_model(openai_embedding_model, component="ProviderPolicy")
    assert_gemini_image_edit_model(gemini_image_edit_model, component="ProviderPolicy")
