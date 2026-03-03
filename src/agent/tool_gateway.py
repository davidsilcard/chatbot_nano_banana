from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict
import json
import uuid

import requests

from src.utils.logger import get_logger

logger = get_logger(__name__)

LocalToolHandler = Callable[..., Any]


@dataclass
class ToolGatewayConfig:
    mode: str = "local"  # valores válidos: local, mcp
    mcp_proxy_url: str | None = None
    timeout_seconds: int = 12
    auth_token: str | None = None


class ToolGateway:
    """
    Gateway de ferramentas com contrato estável para o agente.
    - mode=local: executa handlers locais.
    - mode=mcp: executa via proxy MCP (JSON-RPC) em modo estrito (sem fallback local).
    """

    def __init__(self, *, config: ToolGatewayConfig, local_handlers: Dict[str, LocalToolHandler]):
        self.config = config
        self.local_handlers = dict(local_handlers or {})
        self._validate_config()

    def _validate_config(self) -> None:
        allowed = {"local", "mcp"}
        mode = (self.config.mode or "").strip().lower()
        if mode not in allowed:
            raise ValueError(f"TOOL_CONNECTOR_MODE inválido: '{self.config.mode}'. Permitidos: {sorted(allowed)}")
        if mode == "mcp" and not (self.config.mcp_proxy_url or "").strip():
            raise ValueError("TOOL_CONNECTOR_MODE=mcp exige MCP_PROXY_URL definido.")
        self.config.mode = mode

    def call(self, tool_name: str, **kwargs: Any) -> Any:
        if tool_name not in self.local_handlers:
            raise ValueError(f"Ferramenta '{tool_name}' não registrada no ToolGateway.")

        if self.config.mode == "local":
            return self._call_local(tool_name, **kwargs)

        # mode == mcp
        try:
            return self._call_mcp(tool_name, kwargs)
        except Exception as e:
            logger.error("Falha ao chamar ferramenta via MCP (%s) sem fallback local: %s", tool_name, e)
            raise

    def _call_local(self, tool_name: str, **kwargs: Any) -> Any:
        return self.local_handlers[tool_name](**kwargs)

    def _call_mcp(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments,
            },
        }
        headers = {}
        if (self.config.auth_token or "").strip():
            headers["X-MCP-Token"] = str(self.config.auth_token).strip()
        response = requests.post(
            self.config.mcp_proxy_url,
            json=payload,
            headers=headers,
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise RuntimeError(f"MCP error: {data['error']}")
        result = data.get("result")
        return self._parse_mcp_result(result)

    def _parse_mcp_result(self, result: Any) -> Any:
        # 1) structuredContent é o caminho preferido.
        if isinstance(result, dict):
            if "structuredContent" in result:
                return result.get("structuredContent")
            if "content" in result:
                parsed = self._parse_mcp_content(result.get("content"))
                if parsed is not None:
                    return parsed
            # fallback para proxies que já retornam o objeto final
            return result
        return result

    def _parse_mcp_content(self, content: Any) -> Any:
        if not isinstance(content, list):
            return None
        if not content:
            return []
        texts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                txt = item.get("text")
                if isinstance(txt, str):
                    texts.append(txt)
        if not texts:
            return content

        raw = "\n".join(texts).strip()
        if not raw:
            return []
        # Muitos proxies MCP retornam JSON serializado no campo text.
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
