from __future__ import annotations

from dataclasses import dataclass


ALLOWED_TOOL_CONNECTOR_MODES = {"local", "mcp"}


@dataclass(frozen=True)
class ToolConnectorPolicy:
    search_tools: str = "local"


POLICY = ToolConnectorPolicy(search_tools="local")


def validate_runtime_tool_connector_policy(
    *,
    connector_mode: str,
    mcp_proxy_url: str | None,
) -> None:
    mode = (connector_mode or "").strip().lower()
    if mode not in ALLOWED_TOOL_CONNECTOR_MODES:
        raise RuntimeError(
            f"TOOL_CONNECTOR_MODE inválido: '{connector_mode}'. "
            f"Permitidos: {sorted(ALLOWED_TOOL_CONNECTOR_MODES)}"
        )
    if mode == "mcp" and not (mcp_proxy_url or "").strip():
        raise RuntimeError("TOOL_CONNECTOR_MODE=mcp exige MCP_PROXY_URL definido.")
