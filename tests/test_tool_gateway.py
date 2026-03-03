import json

import pytest

from src.agent.tool_gateway import ToolGateway, ToolGatewayConfig


def test_tool_gateway_local_mode_uses_local_handler():
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="local"),
        local_handlers={"search_products_only": lambda query: [{"id": 1, "query": query}]},
    )
    out = gateway.call("search_products_only", query="renda noiva")
    assert out == [{"id": 1, "query": "renda noiva"}]


def test_tool_gateway_mcp_mode_uses_structured_content(monkeypatch):
    captured_headers = {}

    class _FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "jsonrpc": "2.0",
                "id": "1",
                "result": {
                    "structuredContent": [{"id": 10, "table": "products", "name": "Renda X"}],
                },
            }

    def _fake_post(*_args, **_kwargs):
        captured_headers.update(_kwargs.get("headers") or {})
        return _FakeResponse()

    monkeypatch.setattr("src.agent.tool_gateway.requests.post", _fake_post)
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-mcp", auth_token="token-abc"),
        local_handlers={"search_products_only": lambda query: [{"id": 1, "query": query}]},
    )
    out = gateway.call("search_products_only", query="renda noiva")
    assert isinstance(out, list)
    assert out[0]["id"] == 10
    assert captured_headers.get("X-MCP-Token") == "token-abc"


def test_tool_gateway_mcp_mode_raises_on_proxy_error(monkeypatch):
    class _BrokenResponse:
        def raise_for_status(self):
            raise RuntimeError("network-down")

    def _broken_post(*_args, **_kwargs):
        return _BrokenResponse()

    monkeypatch.setattr("src.agent.tool_gateway.requests.post", _broken_post)
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-mcp"),
        local_handlers={"search_products_only": lambda query: [{"id": 2, "query": query}]},
    )
    with pytest.raises(RuntimeError, match="network-down"):
        gateway.call("search_products_only", query="fallback")


def test_tool_gateway_mcp_mode_parses_text_json(monkeypatch):
    class _TextResponse:
        def raise_for_status(self):
            return None

        def json(self):
            payload = [{"id": 99, "table": "products"}]
            return {
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload)}],
                }
            }

    monkeypatch.setattr("src.agent.tool_gateway.requests.post", lambda *_a, **_k: _TextResponse())
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-mcp"),
        local_handlers={"search_products_only": lambda query: [{"id": 2, "query": query}]},
    )
    out2 = gateway.call("search_products_only", query="text-json")
    assert out2[0]["id"] == 99


def test_tool_gateway_mcp_mode_raises(monkeypatch):
    monkeypatch.setattr("src.agent.tool_gateway.requests.post", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boom")))
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-mcp"),
        local_handlers={"search_products_only": lambda query: [{"id": 2, "query": query}]},
    )
    with pytest.raises(RuntimeError, match="boom"):
        gateway.call("search_products_only", query="should-raise")
