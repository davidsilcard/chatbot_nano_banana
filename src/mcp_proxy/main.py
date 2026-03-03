from __future__ import annotations

from typing import Any, Dict
import os

from fastapi import FastAPI, Header
from pydantic import BaseModel, Field

from src.utils.logger import get_logger

logger = get_logger(__name__)


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: Any = None
    method: str
    params: Dict[str, Any] = Field(default_factory=dict)


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _normalize_backend(raw: str) -> str:
    val = (raw or "local").strip().lower()
    return val if val in {"mock", "local"} else "mock"


def _get_backend() -> str:
    return _normalize_backend(os.getenv("MCP_PROXY_BACKEND", "local"))


def _get_auth_token() -> str:
    return (os.getenv("MCP_PROXY_AUTH_TOKEN", "") or "").strip()


def _mock_search_products(query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    return [
        {
            "id": 9001,
            "table": "products",
            "name": "Produto MCP Demo",
            "description": f"Resultado mock MCP para: {q}",
            "image_urls": [],
            "url": "https://example.com/produto-mcp-demo",
        }
    ]


def _mock_search_faqs(query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    return [
        {
            "id": 8001,
            "table": "faqs",
            "question": "FAQ MCP Demo",
            "answer_text": f"Resposta mock MCP para: {q}",
            "url": "https://example.com/faq-mcp-demo",
        }
    ]


def _mock_search_blog_posts(query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    return [
        {
            "id": 7001,
            "table": "blog_posts",
            "name": "Artigo MCP Demo",
            "description": f"Resumo mock MCP para: {q}",
            "image_urls": [],
            "url": "https://example.com/blog-mcp-demo",
        }
    ]


_LOCAL_TOOLS = None


def _get_local_tools():
    # Import tardio evita custo/desafios de inicialização quando backend=mock.
    global _LOCAL_TOOLS
    if _LOCAL_TOOLS is None:
        from src.agent.tools import ProductTools

        _LOCAL_TOOLS = ProductTools()
    return _LOCAL_TOOLS


def _dispatch_tool(name: str, arguments: Dict[str, Any]) -> Any:
    query = str(arguments.get("query") or "").strip()
    if not query:
        raise ValueError("argument 'query' é obrigatório para tools de busca.")

    backend = _get_backend()
    if backend == "local":
        tools = _get_local_tools()
        local_handlers = {
            "search_products_only": tools._search_products_only_local,
            "search_faqs_only": tools._search_faqs_only_local,
            "search_blog_posts_only": tools._search_blog_posts_only_local,
        }
        if name not in local_handlers:
            raise ValueError(f"tool desconhecida: {name}")
        return local_handlers[name](query=query)

    mock_handlers = {
        "search_products_only": _mock_search_products,
        "search_faqs_only": _mock_search_faqs,
        "search_blog_posts_only": _mock_search_blog_posts,
    }
    if name not in mock_handlers:
        raise ValueError(f"tool desconhecida: {name}")
    return mock_handlers[name](query)


app = FastAPI(
    title="Trama MCP Proxy",
    description="Proxy MCP JSON-RPC para ferramentas do agente",
    version="0.1.0",
)


@app.get("/health")
def health():
    return {"status": "OK", "backend": _get_backend()}


@app.post("/mcp")
def mcp_endpoint(
    payload: JsonRpcRequest,
    x_mcp_token: str | None = Header(default=None, alias="X-MCP-Token"),
):
    expected_token = _get_auth_token()
    if expected_token and (x_mcp_token or "").strip() != expected_token:
        return _jsonrpc_error(payload.id, -32001, "Não autorizado para o proxy MCP.")

    if payload.method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": payload.id,
            "result": {
                "tools": [
                    {"name": "search_products_only"},
                    {"name": "search_faqs_only"},
                    {"name": "search_blog_posts_only"},
                ]
            },
        }

    if payload.method != "tools/call":
        return _jsonrpc_error(payload.id, -32601, f"Método não suportado: {payload.method}")

    params = payload.params or {}
    name = str(params.get("name") or "").strip()
    arguments = params.get("arguments") or {}
    if not name:
        return _jsonrpc_error(payload.id, -32602, "Parâmetro 'name' é obrigatório.")
    if not isinstance(arguments, dict):
        return _jsonrpc_error(payload.id, -32602, "Parâmetro 'arguments' deve ser objeto JSON.")

    try:
        result = _dispatch_tool(name=name, arguments=arguments)
        return {
            "jsonrpc": "2.0",
            "id": payload.id,
            "result": {
                "structuredContent": result,
            },
        }
    except Exception as e:
        logger.error("Falha no proxy MCP ao executar tool '%s': %s", name, e, exc_info=True)
        return _jsonrpc_error(payload.id, -32000, f"Erro ao executar tool '{name}'.", data=str(e))
