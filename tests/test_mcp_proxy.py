from src.mcp_proxy.main import JsonRpcRequest, health, mcp_endpoint


def test_mcp_proxy_health_returns_backend(monkeypatch):
    monkeypatch.setenv("MCP_PROXY_BACKEND", "mock")
    data = health()
    assert data["status"] == "OK"
    assert data["backend"] == "mock"


def test_mcp_proxy_tools_call_returns_structured_content(monkeypatch):
    monkeypatch.setenv("MCP_PROXY_BACKEND", "mock")
    payload = JsonRpcRequest(
        jsonrpc="2.0",
        id="req-1",
        method="tools/call",
        params={
            "name": "search_products_only",
            "arguments": {"query": "renda noiva"},
        },
    )
    body = mcp_endpoint(payload=payload, x_mcp_token=None)
    assert body["id"] == "req-1"
    content = body["result"]["structuredContent"]
    assert isinstance(content, list)
    assert content[0]["table"] == "products"


def test_mcp_proxy_requires_token_when_configured(monkeypatch):
    monkeypatch.setenv("MCP_PROXY_BACKEND", "mock")
    monkeypatch.setenv("MCP_PROXY_AUTH_TOKEN", "secret-token")
    payload = JsonRpcRequest(
        jsonrpc="2.0",
        id="req-2",
        method="tools/call",
        params={
            "name": "search_faqs_only",
            "arguments": {"query": "qualidade"},
        },
    )

    unauthorized = mcp_endpoint(payload=payload, x_mcp_token=None)
    assert unauthorized["error"]["code"] == -32001

    authorized = mcp_endpoint(payload=payload, x_mcp_token="secret-token")
    assert "result" in authorized
