import pytest

from src.config.tool_connector_policy import (
    ALLOWED_TOOL_CONNECTOR_MODES,
    POLICY,
    validate_runtime_tool_connector_policy,
)


def test_tool_connector_policy_defaults_and_allowed_modes():
    assert POLICY.search_tools == "local"
    assert ALLOWED_TOOL_CONNECTOR_MODES == {"local", "mcp"}
    validate_runtime_tool_connector_policy(
        connector_mode="local",
        mcp_proxy_url=None,
    )


def test_tool_connector_policy_rejects_invalid_mode():
    with pytest.raises(RuntimeError):
        validate_runtime_tool_connector_policy(
            connector_mode="invalid",
            mcp_proxy_url=None,
        )


def test_tool_connector_policy_requires_proxy_in_mcp_mode():
    with pytest.raises(RuntimeError):
        validate_runtime_tool_connector_policy(
            connector_mode="mcp",
            mcp_proxy_url="",
        )


def test_tool_connector_policy_accepts_mcp_with_proxy():
    validate_runtime_tool_connector_policy(
        connector_mode="mcp",
        mcp_proxy_url="http://127.0.0.1:8010/mcp",
    )
