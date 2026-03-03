import pytest

from src.agent.tool_gateway import ToolGateway, ToolGatewayConfig


def test_eval_mcp_gateway_is_strict_fail_fast(monkeypatch):
    monkeypatch.setattr(
        "src.agent.tool_gateway.requests.post",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("proxy-down")),
    )
    gateway = ToolGateway(
        config=ToolGatewayConfig(mode="mcp", mcp_proxy_url="http://fake-mcp"),
        local_handlers={"search_products_only": lambda query: [{"id": 7, "source": "local", "query": query}]},
    )
    with pytest.raises(RuntimeError, match="proxy-down"):
        gateway.call("search_products_only", query="renda")


def test_eval_mcp_gateway_requires_proxy_url():
    with pytest.raises(ValueError, match="MCP_PROXY_URL"):
        ToolGateway(
            config=ToolGatewayConfig(mode="mcp", mcp_proxy_url=""),
            local_handlers={"search_products_only": lambda query: [{"id": 8, "source": "local", "query": query}]},
        )
