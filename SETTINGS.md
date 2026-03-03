Configuração (Settings)

Resumo das variáveis lidas pela aplicação via Pydantic Settings (`src/config/settings.py`).

- OPENAI_API_KEY: chave da OpenAI (ChatGPT – vendedor e embeddings)
- OPENAI_CHAT_MODEL: modelo OpenAI para o agente principal (determinístico)
- OPENAI_CHAT_FRIENDLY_MODEL: modelo OpenAI para o formatador (tom/friendly)
- OPENAI_EMBEDDING_MODEL: modelo OpenAI para embeddings
- OPENAI_UTILITY_MODEL: modelo OpenAI para cliente utilitário legado
- OPENAI_VISION_MODERATION_MODEL: modelo OpenAI para moderação de imagem
- GOOGLE_IMAGE_API_KEY: chave do Google Gemini (somente visão/edição de imagem)
- GEMINI_IMAGE_EDIT_MODEL: modelo Gemini para edição de imagem
- OBSERVABILITY_ENABLED: habilita tracing do orquestrador (padrão `true`)
- TRACE_SLOW_THRESHOLD_MS: limiar para log de execução lenta (ms)
- TRACE_EXPORT_JSONL_PATH: caminho opcional para persistir traces em JSONL
- TOOL_CONNECTOR_MODE: backend de ferramentas (`local` ou `mcp`)
- MCP_PROXY_URL: URL do proxy MCP (JSON-RPC `tools/call`)
- MCP_REQUEST_TIMEOUT_SECONDS: timeout de chamada MCP
- MCP_FAIL_FAST: se `true`, falha sem fallback local quando MCP indisponível
- MCP_PROXY_AUTH_TOKEN: token opcional enviado no header `X-MCP-Token` para autenticar no proxy MCP
- API_AUTH_ENABLED: habilita autenticação por header `X-API-Key` (padrão `true`)
- API_AUTH_TOKEN: token obrigatório para consumir endpoints privados da API
- ENABLE_CONFIG_ENDPOINT: habilita rota de diagnóstico `/config` (padrão `false`)
- CORS_ALLOWED_ORIGINS: lista separada por vírgula com origens permitidas no CORS
- DB_NAME: nome do banco PostgreSQL (ex.: tramavision_pgvector)
- DB_USER: usuário principal do banco (escrita)
- DB_PASSWORD: senha do usuário principal
- DB_HOST: host do banco (em Compose: `db`)
- DB_PORT: porta do banco (padrão 5432)
- DB_SSLMODE: modo TLS do PostgreSQL (`require` recomendado, `prefer` apenas para dev local)
- DB_IA_USER: usuário somente leitura (agente) – opcional
- DB_IA_PASSWORD: senha do usuário somente leitura – opcional
- DB_POOL_MAX_SIZE: tamanho máximo do pool de conexões (padrão 5)
- EMBEDDING_DIMENSION: dimensão do vetor pgvector (padrão 768)

Onde definir
- `.env` na raiz do projeto (recomendado em dev). Há um exemplo em `.env.example`.
- Variáveis de ambiente do sistema (produção/servidor).

Observações
- A API usa ChatGPT (OpenAI) para conversa e embeddings; Gemini fica restrito à visão/edição de imagem.
- A política central de providers fica em `src/config/provider_policy.py` e é validada em runtime no startup da API.
- Os nomes dos modelos vêm do `.env`, mas são validados por allowlist na policy para evitar desvios.
- Tracing por etapa do grafo fica em `src/observability/tracing.py` e é integrado no orquestrador.
- A política de conectores de ferramentas fica em `src/config/tool_connector_policy.py`; em `mcp` o fallback local é controlado por `MCP_FAIL_FAST`.
- O proxy MCP de referência deste repositório está em `src/mcp_proxy/main.py` (endpoint `POST /mcp`).
- O proxy usa `MCP_PROXY_BACKEND=local|mock` (variável do processo do proxy, não da API principal). Padrão: `local`.
- Há smoke scripts para validar integração MCP: `make smoke-mcp` e `make smoke-mcp-full`.
- No `docker-compose.yml`, `DB_HOST` e `DB_PORT` são sobrescritos para o serviço interno `db`.
- O endpoint `/config` fica desativado por padrão e deve ser habilitado apenas temporariamente para troubleshooting.
