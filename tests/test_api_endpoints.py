import asyncio
import io
import os
import sys
import pytest
from PIL import Image

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.api.main import (
    app,
    ChatRequest,
    chat_endpoint,
    generate_preview,
)
from src.agent.session_manager import session_manager
from src.config.settings import get_settings


class FakeAgent:
    async def process_query(self, query: str, session_id: str):
        return {
            "text": f"Você disse: {query}",
            "products": [
                {"id": 1, "name": "Renda A", "description": "Fina", "image_urls": [], "table": "products"}
            ],
        }

    def close(self):
        pass


class FakeImageProcessor:
    def generate_preview(self, **kwargs):
        img = Image.new("RGB", (4, 4), color=(255, 0, 0))
        return img


class FakeUploadFile:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    async def read(self) -> bytes:
        return self._payload


@pytest.fixture(autouse=True)
def _disable_auth_for_api_tests():
    settings = get_settings()
    prev_enabled = settings.API_AUTH_ENABLED
    prev_token = settings.API_AUTH_TOKEN
    settings.API_AUTH_ENABLED = False
    settings.API_AUTH_TOKEN = "test-token"
    app.dependency_overrides.clear()
    yield
    settings.API_AUTH_ENABLED = prev_enabled
    settings.API_AUTH_TOKEN = prev_token
    app.dependency_overrides.clear()


def test_chat_endpoint_with_fake_agent():
    response = asyncio.run(chat_endpoint(ChatRequest(text="olá", session_id="s1"), agent=FakeAgent()))
    assert response.session_id == "s1"
    assert "content" in response.model_dump()
    assert "Você disse" in response.content["text"]
    assert isinstance(response.content.get("products"), list)


def test_generate_preview_with_fake_image_processor():
    # Prepara sessão com produto selecionado
    session_id = "sess-img-1"
    state = session_manager.get_or_create_session(session_id)
    state.selected_product = {"id": 1, "description": "produto teste"}
    session_manager.update_session(session_id, state)

    # Cria imagem em memória
    img_bytes = io.BytesIO()
    Image.new("RGB", (2, 2), color=(0, 255, 0)).save(img_bytes, format="PNG")
    upload = FakeUploadFile(payload=img_bytes.getvalue())

    response = asyncio.run(
        generate_preview(
            image=upload,
            edit_instruction="aplique o produto",
            session_id=session_id,
            color=None,
            hex=None,
            agent=FakeAgent(),
            image_processor=FakeImageProcessor(),
        )
    )
    assert response.media_type == "image/png"
