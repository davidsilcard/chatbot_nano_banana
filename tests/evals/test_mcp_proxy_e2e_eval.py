from src.agent.tool_gateway import ToolGateway, ToolGatewayConfig
from src.mcp_proxy.main import JsonRpcRequest, mcp_endpoint


class _RequestsLikeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _bridge_requests_post():
    def _fake_post(url, json=None, headers=None, timeout=None):  # noqa: ARG001
        rpc = JsonRpcRequest(**(json or {}))
        payload = mcp_endpoint(payload=rpc, x_mcp_token=(headers or {}).get("X-MCP-Token"))
        return _RequestsLikeResponse(payload)

    return _fake_post


def test_eval_gateway_to_mcp_proxy_mock(monkeypatch):
    monkeypatch.setenv("MCP_PROXY_BACKEND", "mock")
    monkeypatch.delenv("MCP_PROXY_AUTH_TOKEN", raising=False)
    monkeypatch.setattr("src.agent.tool_gateway.requests.post", _bridge_requests_post())

    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-proxy/mcp"),
        local_handlers={"search_products_only": lambda query: [{"id": 1, "source": "local", "query": query}]},
    )
    out = gateway.call("search_products_only", query="renda")
    assert out and out[0]["id"] == 9001
    assert out[0]["table"] == "products"


def test_eval_gateway_to_mcp_proxy_with_token(monkeypatch):
    monkeypatch.setenv("MCP_PROXY_BACKEND", "mock")
    monkeypatch.setenv("MCP_PROXY_AUTH_TOKEN", "token-123")
    monkeypatch.setattr("src.agent.tool_gateway.requests.post", _bridge_requests_post())

    gateway = ToolGateway(
        config=ToolGatewayConfig(
            mode="mcp",
            mcp_proxy_url="http://fake-proxy/mcp",
            auth_token="token-123",
        ),
        local_handlers={"search_faqs_only": lambda query: [{"id": 2, "source": "local", "query": query}]},
    )
    out = gateway.call("search_faqs_only", query="qualidade")
    assert out and out[0]["table"] == "faqs"
