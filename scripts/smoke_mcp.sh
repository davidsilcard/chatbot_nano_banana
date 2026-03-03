#!/usr/bin/env bash
set -euo pipefail

MODE="basic"
if [[ "${1:-}" == "--full-chat" ]]; then
  MODE="full-chat"
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

# Evita problemas de permissão no cache do uv em ambientes restritos.
export UV_CACHE_DIR="${UV_CACHE_DIR:-/tmp/uv-cache}"
# Força bypass de proxy para tráfego local (comum em redes corporativas/WSL).
export NO_PROXY="${NO_PROXY:-localhost,127.0.0.1,::1}"
export no_proxy="${no_proxy:-${NO_PROXY}}"

# Carrega .env com quoting seguro (evita expansão de '$' do shell).
# Variáveis já definidas no ambiente atual têm precedência.
if [[ "${LOAD_DOTENV:-1}" == "1" ]] && [[ -f ".env" ]]; then
  # shellcheck disable=SC2046
  eval "$(
    uv run python scripts/load_dotenv_exports.py .env
  )"
fi

API_HOST="${API_HOST:-127.0.0.1}"
API_PORT="${API_PORT:-8000}"
MCP_PROXY_HOST="${MCP_PROXY_HOST:-127.0.0.1}"
MCP_PROXY_PORT="${MCP_PROXY_PORT:-8010}"
MCP_PROXY_URL="${MCP_PROXY_URL:-http://${MCP_PROXY_HOST}:${MCP_PROXY_PORT}/mcp}"
CURL_NO_PROXY=(--noproxy '*')

MCP_PROXY_BACKEND="${MCP_PROXY_BACKEND:-local}"
MCP_PROXY_AUTH_TOKEN="${MCP_PROXY_AUTH_TOKEN:-}"
MCP_REQUEST_TIMEOUT_SECONDS="${MCP_REQUEST_TIMEOUT_SECONDS:-12}"
API_AUTH_TOKEN="${API_AUTH_TOKEN:-smoke-token}"
CHAT_TIMEOUT_SECONDS="${CHAT_TIMEOUT_SECONDS:-60}"

PROXY_PID=""
API_PID=""
PROXY_LOG="${TMPDIR:-/tmp}/trama_mcp_proxy_smoke.log"
API_LOG="${TMPDIR:-/tmp}/trama_api_smoke.log"

print_log_excerpt() {
  local file="$1"
  local lines="${2:-80}"
  if [[ -f "${file}" ]]; then
    echo "----- log: ${file} (últimas ${lines} linhas) -----"
    tail -n "${lines}" "${file}" || true
    echo "----- fim do log -----"
  else
    echo "[smoke-mcp] log não encontrado: ${file}"
  fi
}

cleanup() {
  if [[ -n "${API_PID}" ]] && kill -0 "${API_PID}" >/dev/null 2>&1; then
    kill "${API_PID}" >/dev/null 2>&1 || true
    wait "${API_PID}" 2>/dev/null || true
  fi
  if [[ -n "${PROXY_PID}" ]] && kill -0 "${PROXY_PID}" >/dev/null 2>&1; then
    kill "${PROXY_PID}" >/dev/null 2>&1 || true
    wait "${PROXY_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

wait_http_ok() {
  local url="$1"
  local tries="${2:-30}"
  local sleep_s="${3:-1}"
  for _ in $(seq 1 "${tries}"); do
    if curl "${CURL_NO_PROXY[@]}" -sS -m 2 "${url}" >/dev/null 2>&1; then
      return 0
    fi
    sleep "${sleep_s}"
  done
  return 1
}

echo "[smoke-mcp] Iniciando proxy MCP em ${MCP_PROXY_HOST}:${MCP_PROXY_PORT} (backend=${MCP_PROXY_BACKEND})..."
MCP_PROXY_BACKEND="${MCP_PROXY_BACKEND}" \
MCP_PROXY_AUTH_TOKEN="${MCP_PROXY_AUTH_TOKEN}" \
  uv run uvicorn src.mcp_proxy.main:app --host "${MCP_PROXY_HOST}" --port "${MCP_PROXY_PORT}" >"${PROXY_LOG}" 2>&1 &
PROXY_PID="$!"

if ! wait_http_ok "http://${MCP_PROXY_HOST}:${MCP_PROXY_PORT}/health" 30 1; then
  echo "[smoke-mcp] ERRO: proxy MCP não ficou pronto. Log: ${PROXY_LOG}"
  print_log_excerpt "${PROXY_LOG}" 120
  exit 1
fi
echo "[smoke-mcp] Proxy MCP pronto."

AUTH_HEADER=()
if [[ -n "${MCP_PROXY_AUTH_TOKEN}" ]]; then
  AUTH_HEADER=(-H "X-MCP-Token: ${MCP_PROXY_AUTH_TOKEN}")
fi

LIST_PAYLOAD='{"jsonrpc":"2.0","id":"smoke-list","method":"tools/list","params":{}}'
LIST_RESPONSE="$(
  curl "${CURL_NO_PROXY[@]}" -sS -m "${MCP_REQUEST_TIMEOUT_SECONDS}" \
    -X POST "${MCP_PROXY_URL}" \
    -H "Content-Type: application/json" \
    "${AUTH_HEADER[@]}" \
    -d "${LIST_PAYLOAD}"
)"
if [[ "${LIST_RESPONSE}" != *'"tools"'* ]]; then
  echo "[smoke-mcp] ERRO: resposta inválida em tools/list: ${LIST_RESPONSE}"
  exit 1
fi
echo "[smoke-mcp] tools/list OK"

CALL_PAYLOAD='{"jsonrpc":"2.0","id":"smoke-call","method":"tools/call","params":{"name":"search_products_only","arguments":{"query":"renda noiva"}}}'
CALL_RESPONSE="$(
  curl "${CURL_NO_PROXY[@]}" -sS -m "${MCP_REQUEST_TIMEOUT_SECONDS}" \
    -X POST "${MCP_PROXY_URL}" \
    -H "Content-Type: application/json" \
    "${AUTH_HEADER[@]}" \
    -d "${CALL_PAYLOAD}"
)"
if [[ "${CALL_RESPONSE}" != *'"structuredContent"'* ]]; then
  echo "[smoke-mcp] ERRO: resposta inválida em tools/call: ${CALL_RESPONSE}"
  exit 1
fi
echo "[smoke-mcp] tools/call OK"

echo "[smoke-mcp] Validando gateway MCP -> proxy..."
MCP_PROXY_URL_ENV="${MCP_PROXY_URL}" \
MCP_PROXY_AUTH_TOKEN_ENV="${MCP_PROXY_AUTH_TOKEN}" \
MCP_REQUEST_TIMEOUT_SECONDS_ENV="${MCP_REQUEST_TIMEOUT_SECONDS}" \
  uv run python - <<'PY'
import os
from src.agent.tool_gateway import ToolGateway, ToolGatewayConfig

gateway = ToolGateway(
    config=ToolGatewayConfig(
        mode="mcp",
        mcp_proxy_url=os.environ["MCP_PROXY_URL_ENV"],
        timeout_seconds=int(os.environ.get("MCP_REQUEST_TIMEOUT_SECONDS_ENV", "12")),
        auth_token=os.environ.get("MCP_PROXY_AUTH_TOKEN_ENV") or None,
    ),
    local_handlers={"search_products_only": lambda query: [{"id": 1, "query": query}]},
)

result = gateway.call("search_products_only", query="renda noiva")
if not isinstance(result, list) or not result:
    raise SystemExit("resultado vazio do gateway MCP")
print("[smoke-mcp] gateway OK:", result[0].get("table"), result[0].get("id"))
PY

if [[ "${MODE}" != "full-chat" ]]; then
  echo "[smoke-mcp] Smoke básico concluído com sucesso."
  exit 0
fi

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "[smoke-mcp] ERRO: modo full-chat exige OPENAI_API_KEY no ambiente."
  exit 1
fi

echo "[smoke-mcp] Iniciando API principal em ${API_HOST}:${API_PORT} com TOOL_CONNECTOR_MODE=mcp..."
TOOL_CONNECTOR_MODE="mcp" \
MCP_PROXY_URL="${MCP_PROXY_URL}" \
MCP_REQUEST_TIMEOUT_SECONDS="${MCP_REQUEST_TIMEOUT_SECONDS}" \
MCP_PROXY_AUTH_TOKEN="${MCP_PROXY_AUTH_TOKEN}" \
API_AUTH_ENABLED="true" \
API_AUTH_TOKEN="${API_AUTH_TOKEN}" \
  uv run uvicorn src.api.main:app --host "${API_HOST}" --port "${API_PORT}" >"${API_LOG}" 2>&1 &
API_PID="$!"

if ! wait_http_ok "http://${API_HOST}:${API_PORT}/health" 30 1; then
  echo "[smoke-mcp] ERRO: API principal não ficou pronta. Log: ${API_LOG}"
  print_log_excerpt "${API_LOG}" 160
  exit 1
fi
echo "[smoke-mcp] API principal pronta."

set +e
CHAT_RESPONSE="$(
  curl "${CURL_NO_PROXY[@]}" -sS -m "${CHAT_TIMEOUT_SECONDS}" \
    -X POST "http://${API_HOST}:${API_PORT}/chat" \
    -H "X-API-Key: ${API_AUTH_TOKEN}" \
    -H "Content-Type: application/json" \
    -d '{"text":"Quero renda para vestido de noiva","session_id":"smoke-mcp-full"}'
)"
CHAT_RC=$?
set -e

if [[ "${CHAT_RC}" -ne 0 ]]; then
  echo "[smoke-mcp] ERRO: timeout/falha no /chat (rc=${CHAT_RC}, timeout=${CHAT_TIMEOUT_SECONDS}s)."
  print_log_excerpt "${API_LOG}" 200
  exit "${CHAT_RC}"
fi

if [[ "${CHAT_RESPONSE}" == *'"detail"'* ]]; then
  echo "[smoke-mcp] ERRO: /chat retornou erro: ${CHAT_RESPONSE}"
  print_log_excerpt "${API_LOG}" 160
  exit 1
fi

if [[ "${CHAT_RESPONSE}" != *'"session_id"'* ]]; then
  echo "[smoke-mcp] ERRO: /chat sem session_id: ${CHAT_RESPONSE}"
  exit 1
fi

echo "[smoke-mcp] /chat OK"
echo "[smoke-mcp] Smoke full-chat concluído com sucesso."
