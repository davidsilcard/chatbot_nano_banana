.PHONY: help lock sync export-reqs check-providers test eval run run-mcp-proxy run-mcp-proxy-mock smoke-mcp smoke-mcp-full smoke-mcp-mock smoke-mcp-full-mock

help:
	@echo "Targets disponíveis:"
	@echo "  lock          - atualiza o uv.lock"
	@echo "  sync          - sincroniza o ambiente virtual (.venv) com uv.lock"
	@echo "  export-reqs   - exporta requirements.txt a partir do uv.lock"
	@echo "  check-providers - valida isolamento de providers (OpenAI/Gemini)"
	@echo "  test          - executa a suíte de testes (pytest)"
	@echo "  eval          - executa a suíte de avaliação contínua (tests/evals)"
	@echo "  run           - inicia a API localmente (uvicorn)"
	@echo "  run-mcp-proxy - inicia o proxy MCP local (backend=local)"
	@echo "  run-mcp-proxy-mock - inicia o proxy MCP em modo mock"
	@echo "  smoke-mcp     - smoke básico de MCP (backend=local)"
	@echo "  smoke-mcp-full - smoke completo (backend=local)"
	@echo "  smoke-mcp-mock - smoke básico em backend mock"
	@echo "  smoke-mcp-full-mock - smoke completo em backend mock"

lock:
	uv lock

sync:
	uv sync --frozen

export-reqs:
	uv export --frozen --no-dev --format requirements.txt --no-hashes --output-file requirements.txt

check-providers:
	bash scripts/check_provider_boundaries.sh

test:
	uv run pytest -q

eval:
	uv run pytest -q tests/evals

run:
	uv run uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000

run-mcp-proxy:
	MCP_PROXY_BACKEND=local uv run uvicorn src.mcp_proxy.main:app --reload --host 0.0.0.0 --port 8010

run-mcp-proxy-mock:
	MCP_PROXY_BACKEND=mock uv run uvicorn src.mcp_proxy.main:app --reload --host 0.0.0.0 --port 8010

smoke-mcp:
	MCP_PROXY_BACKEND=local bash scripts/smoke_mcp.sh

smoke-mcp-full:
	MCP_PROXY_BACKEND=local bash scripts/smoke_mcp.sh --full-chat

smoke-mcp-mock:
	MCP_PROXY_BACKEND=mock bash scripts/smoke_mcp.sh

smoke-mcp-full-mock:
	MCP_PROXY_BACKEND=mock bash scripts/smoke_mcp.sh --full-chat
