#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

echo "[provider-check] Validando fronteiras de providers..."

HAS_RG=0
if command -v rg >/dev/null 2>&1; then
  HAS_RG=1
else
  echo "[provider-check] rg não encontrado; usando fallback com grep."
fi

search() {
  local pattern="$1"
  shift
  if [[ "${HAS_RG}" -eq 1 ]]; then
    rg -n "${pattern}" "$@"
  else
    grep -R -n -I --exclude-dir='__pycache__' -E -- "${pattern}" "$@"
  fi
}

search_py() {
  local pattern="$1"
  if [[ "${HAS_RG}" -eq 1 ]]; then
    rg -n "${pattern}" src --glob '*.py'
  else
    # shellcheck disable=SC2016
    find src -type f -name '*.py' -print0 | xargs -0 grep -n -E -- "${pattern}"
  fi
}

# 1) Google SDK só pode aparecer no image_processor.
google_imports="$(search_py '^\s*(from|import)\s+google' || true)"
violations="$(printf '%s\n' "${google_imports}" | grep -v '^src/vision/image_processor\.py:' || true)"
if [[ -n "${violations}" ]]; then
  echo "[provider-check] ERRO: import Google SDK fora de src/vision/image_processor.py"
  printf '%s\n' "${violations}"
  exit 1
fi

# 2) image_processor deve usar somente google-genai (sem SDK legado).
if search 'google\.generativeai' src/vision/image_processor.py >/dev/null; then
  echo "[provider-check] ERRO: SDK legado google.generativeai detectado em image_processor.py"
  exit 1
fi

if ! search 'from google import genai' src/vision/image_processor.py >/dev/null; then
  echo "[provider-check] ERRO: import de google-genai ausente em image_processor.py"
  exit 1
fi

# 3) Allowlists da policy devem existir e conter os modelos aprovados.
if ! search 'ALLOWED_OPENAI_CHAT_MODELS' src/config/provider_policy.py >/dev/null; then
  echo "[provider-check] ERRO: allowlist de chat OpenAI ausente na policy."
  exit 1
fi

if ! search 'ALLOWED_OPENAI_EMBEDDING_MODELS' src/config/provider_policy.py >/dev/null; then
  echo "[provider-check] ERRO: allowlist de embeddings OpenAI ausente na policy."
  exit 1
fi

if ! search 'ALLOWED_GEMINI_IMAGE_EDIT_MODELS' src/config/provider_policy.py >/dev/null; then
  echo "[provider-check] ERRO: allowlist de image_edit Gemini ausente na policy."
  exit 1
fi

if ! search '"gemini-2\.5-flash-image-preview"' src/config/provider_policy.py >/dev/null; then
  echo "[provider-check] ERRO: modelo Gemini aprovado ausente na policy."
  exit 1
fi

# 4) image_processor deve usar o modelo vindo do .env, com validação de policy.
if ! search 'self\.image_edit_model\s*=\s*settings\.GEMINI_IMAGE_EDIT_MODEL' src/vision/image_processor.py >/dev/null; then
  echo "[provider-check] ERRO: image_processor não usa GEMINI_IMAGE_EDIT_MODEL do ambiente."
  exit 1
fi

if ! search 'model=self\.image_edit_model' src/vision/image_processor.py >/dev/null; then
  echo "[provider-check] ERRO: generate_preview não usa self.image_edit_model."
  exit 1
fi

# 5) Módulos de runtime não podem hardcodar nomes de modelos no parâmetro model=.
if search_py 'model="(gpt-4o|gpt-4o-mini|text-embedding-3-small|gemini-2\.5-flash-image-preview)"' >/dev/null; then
  echo "[provider-check] ERRO: hardcode de modelo detectado em código runtime."
  search_py 'model="(gpt-4o|gpt-4o-mini|text-embedding-3-small|gemini-2\.5-flash-image-preview)"'
  exit 1
fi

# 6) Variáveis de ambiente de modelos devem ser referenciadas nos pontos corretos.
if ! search 'OPENAI_CHAT_MODEL|OPENAI_CHAT_FRIENDLY_MODEL' src/agent/langchain_agent.py >/dev/null; then
  echo "[provider-check] ERRO: LangChainAgent não usa modelos OpenAI via env."
  exit 1
fi

if ! search 'OPENAI_EMBEDDING_MODEL' src/rag/embedding_service.py >/dev/null; then
  echo "[provider-check] ERRO: EmbeddingService não usa modelo OpenAI via env."
  exit 1
fi

if ! search 'OPENAI_UTILITY_MODEL' src/llm/llm_client.py >/dev/null; then
  echo "[provider-check] ERRO: LLMClient não usa OPENAI_UTILITY_MODEL via env."
  exit 1
fi

if ! search 'OPENAI_VISION_MODERATION_MODEL' src/vision/vision_moderator.py >/dev/null; then
  echo "[provider-check] ERRO: VisionModerator não usa OPENAI_VISION_MODERATION_MODEL via env."
  exit 1
fi

if ! search 'GEMINI_IMAGE_EDIT_MODEL' src/vision/image_processor.py >/dev/null; then
  echo "[provider-check] ERRO: ImageProcessor não usa GEMINI_IMAGE_EDIT_MODEL via env."
  exit 1
fi

# 7) Chave legada não deve mais ser usada no código da aplicação/testes.
if search 'GOOGLE_API_KEY' src tests >/dev/null; then
  echo "[provider-check] ERRO: referência legada GOOGLE_API_KEY encontrada."
  search 'GOOGLE_API_KEY' src tests
  exit 1
fi

echo "[provider-check] OK"
