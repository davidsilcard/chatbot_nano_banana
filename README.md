# Trama-Vision

Assistente de IA multimodal para recomendação de produtos Zanotti, capaz de entender o contexto dos produtos, analisar imagens de clientes e recomendar soluções com precisão.

## Visão Geral do Projeto

O Trama-Vision é um projeto de Inteligência Artificial que visa criar um assistente virtual avançado para o e-commerce da Zanotti. O sistema é projetado para:

1.  **Coletar Conhecimento:** Fazer scraping de dados de produtos e posts do blog do site da Zanotti.
2.  **Construir uma Base de Conhecimento (RAG):** Indexar os dados textuais em um banco de dados vetorial (PostgreSQL + pgvector) para permitir buscas semânticas.
3.  **Analisar Imagens:** Utilizar modelos de visão computacional para entender imagens enviadas pelos usuários.
4.  **Recomendar Produtos:** Com base em texto e imagem, o sistema dialoga com o usuário para recomendar os produtos mais adequados.

### Arquitetura de Orquestração (Stateful Graph)

O fluxo do chatbot usa um orquestrador stateful em grafo (supervisor + especialistas):

1. `optimize`: otimiza a query (com retry em caso de saída vazia).
2. `enrich_context`: anexa estado de sessão (`intent_flags`, `selected_product`).
3. `route`: decide e executa ferramentas especialistas (FAQ/produtos/blog).
4. `format`: formata resposta final estruturada (`final_answer`).

Esse desenho substitui a cadeia linear rígida por transições explícitas com estado, facilitando evolução, observabilidade e tratamento explícito de erros.

## Configuração do Ambiente

Você pode configurar o projeto de duas maneiras: localmente (requer Python e PostgreSQL instalados na sua máquina) ou via Docker (recomendado para um ambiente isolado e consistente).

### Pré-requisitos

- [Python 3.12+](https://www.python.org/)
- [uv](https://docs.astral.sh/uv/) para gerenciamento de dependências e execução dos comandos Python.
- [Docker](https://docs.docker.com/get-docker/) e [Docker Compose](https://docs.docker.com/compose/install/) (para a abordagem com Docker).
- Git para clonar o repositório.

### 1. Clonar o Repositório

```bash
git clone https://github.com/davidsczanotti/trama-vision.git
cd trama-vision
```

### 2. Configurar Variáveis de Ambiente

Copie o arquivo de exemplo `.env.example` para um novo arquivo chamado `.env` e preencha as variáveis, especialmente:
- `API_AUTH_TOKEN` (obrigatório para autenticar chamadas privadas da API)
- `OPENAI_API_KEY` e `GOOGLE_IMAGE_API_KEY`
- modelos (`OPENAI_*_MODEL` e `GEMINI_IMAGE_EDIT_MODEL`)
- observabilidade (`OBSERVABILITY_ENABLED`, `TRACE_SLOW_THRESHOLD_MS`, `TRACE_EXPORT_JSONL_PATH`)
- conectores de ferramentas (`TOOL_CONNECTOR_MODE`, `MCP_PROXY_URL`, `MCP_REQUEST_TIMEOUT_SECONDS`, `MCP_PROXY_AUTH_TOKEN`)
- credenciais de banco (`DB_*`) e `DB_SSLMODE` (`require` recomendado; `prefer` apenas para dev local sem TLS)

Nota: Gemini (`google-genai`) é usado somente para visão/edição de imagem. Conversa e embeddings usam OpenAI.

```bash
cp .env.example .env
```

Restrinja permissões do arquivo de ambiente:

```bash
chmod 600 .env
```

### 3. Instalar Dependências

Use o `uv` para criar/sincronizar o ambiente virtual local (`.venv`) com as dependências do projeto.

```bash
uv sync
```

### Subir o Site na Maquina

Para iniciar a API local (site em `http://localhost:8000`):

```bash
uv run uvicorn src.api.main:app --reload --host 0.0.0.0 --port 8000
```

Para reduzir ruído de logs e mostrar só o mais importante:

```powershell
$env:LOG_LEVEL="WARNING"
uv run uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
```

Níveis disponíveis em `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (padrão: `INFO`).

Opcional via Docker:

```bash
docker compose up --build -d
```

### 4. Consumindo a API com autenticação

Com `API_AUTH_ENABLED=true`, envie o header `X-API-Key` nos endpoints privados:

```bash
export TRAMA_API_TOKEN='seu-token'
curl -s -X POST http://localhost:8000/chat \
  -H "X-API-Key: ${TRAMA_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"text":"Olá","session_id":"sess-demo"}'
```

### 5. Regras de Provider (obrigatórias)

- Política central em `src/config/provider_policy.py`:
  - `chat=openai`
  - `embeddings=openai`
  - `image_edit=gemini`
  - nomes de modelos vindos do `.env`, validados por allowlist
- Validação automática:
  - Runtime: a API falha na inicialização se a política estiver inconsistente.
  - Arquitetura: `tests/test_provider_architecture.py`.
  - Gate: `bash scripts/check_provider_boundaries.sh`.

Recomendado no fluxo local:

```bash
make check-providers
uv run pytest -q
make eval
```

Para bloquear violações antes do commit:

```bash
uv run pre-commit install
uv run pre-commit run --all-files
```

### 6. Observabilidade e Eval Contínuo

- Tracing por execução no grafo (`trace_id`, spans por nó, duração, retries e status).
- Logs de execução lenta com limiar configurável (`TRACE_SLOW_THRESHOLD_MS`).
- Export opcional de traces em JSONL (`TRACE_EXPORT_JSONL_PATH`).
- Suíte de avaliação contínua em `tests/evals` (rodar com `make eval`).

### 7. Integração de Ferramentas via MCP

- Gateway central de ferramentas em `src/agent/tool_gateway.py` com dois modos:
  - `local`: usa conectores locais (`HybridSearch/Retriever`).
  - `mcp`: chama `tools/call` via proxy MCP JSON-RPC (`MCP_PROXY_URL`).
- Em `mcp`, o gateway opera em modo estrito: se o proxy falhar, a requisição falha (sem fallback local).
- Autenticação opcional do proxy via `MCP_PROXY_AUTH_TOKEN` (header `X-MCP-Token`).
- Policy de runtime para conector em `src/config/tool_connector_policy.py`.

Subir proxy MCP de referência (backend `local` por padrão):

```bash
make run-mcp-proxy
```

Opções de backend do proxy:
- `MCP_PROXY_BACKEND=local` (padrão): usa `ProductTools` locais (`HybridSearch/Retriever`) e exige as mesmas credenciais (`DB_*`, `GOOGLE_IMAGE_API_KEY`).
- `MCP_PROXY_BACKEND=mock`: respostas determinísticas para validação de integração.

Para testar a API principal em modo MCP:

```bash
# .env (API principal)
TOOL_CONNECTOR_MODE=mcp
MCP_PROXY_URL=http://127.0.0.1:8010/mcp
MCP_PROXY_AUTH_TOKEN=
```

Smoke tests:

```bash
# proxy + gateway MCP (backend local real)
make smoke-mcp

# proxy + API + /chat (backend local real; exige OPENAI_API_KEY e DB acessível)
make smoke-mcp-full

# variações em mock (quando quiser isolar dependências de DB)
make smoke-mcp-mock
make smoke-mcp-full-mock
```

Smoke MCP no GitHub Actions:
- Workflow: `Smoke MCP` (`.github/workflows/smoke-mcp.yml`)
- Trigger: manual (`workflow_dispatch`)
- Modos:
  - `mock-basic`: não depende de DB/LLM reais.
  - `mock-full`: executa API + `/chat` e exige secrets mínimos (`OPENAI_API_KEY`, `GOOGLE_IMAGE_API_KEY`, `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`).

Nota sobre `.env`:
- O script de smoke já carrega `.env` automaticamente com parsing seguro (sem expansão de `$` em senhas).
- Variáveis passadas inline no comando continuam tendo prioridade (ex.: `API_PORT=8002 CHAT_TIMEOUT_SECONDS=120 make smoke-mcp-full`).
- Para desativar esse carregamento automático, use `LOAD_DOTENV=0`.

### 8. Roadmap Técnico (status)

- ✅ `1.` Stateful orchestration com grafo (nós, estado explícito, retry e erros explícitos).
- ✅ `2.` Structured Outputs estrito nas saídas críticas (otimizador e formatador com `json_schema + strict`).
- ✅ `3.` Observabilidade + tracing + eval contínuo (traces por nó + suíte de avaliação em CI).
- ✅ `4.` Integração de ferramentas via MCP (gateway + modo `mcp` estrito sem fallback local).
- ✅ `5.` Roteamento de modelo por tarefa com policy central.

## Executando o Pipeline de Dados

O pipeline de dados é responsável por configurar o banco de dados, coletar os dados via scraping e gerar os embeddings (vetores) para a busca semântica.

### Execução Local

Se você configurou o ambiente localmente e tem o PostgreSQL rodando na sua máquina, execute o seguinte comando para rodar todo o pipeline de uma só vez:

```bash
uv run python scripts/run_pipeline.py
```

Este comando irá executar, em sequência:
1.  `initialize_database.py`: Cria as tabelas no banco de dados.
2.  `clear_database_tables.py`: Limpa as tabelas para garantir uma nova carga de dados.
3.  Executa os spiders do Scrapy (`blog_api` e `products`) para coletar os dados.
4.  `run_embedding_generator.py`: Gera e armazena os vetores de embedding.
5.  `build_blog_product_relations.py` (opcional): Pré-computa as relações entre artigos do blog e produtos para recomendações mais rápidas (desative com `BUILD_BLOG_PRODUCT_RELATIONS=false`).

### Execução com Docker (Recomendado)

A abordagem com Docker simplifica a configuração do ambiente. O Dockerfile instala as dependências diretamente via `uv` a partir do `pyproject.toml` e `uv.lock`.

1.  **Construa e inicie os contêineres:**

    ```bash
    docker compose up --build -d
    ```

    Observação: no `docker-compose.yml` atual, apenas o serviço `app` é iniciado.
    O banco de dados é externo e deve ser configurado pelas variáveis `DB_*` no `.env`.

2.  **Execute o pipeline completo dentro do contêiner:**

    ```bash
    docker compose exec app scripts/run_pipeline.py
    ```

Ao final da execução, o banco configurado nas variáveis `DB_*` estará populado e pronto para ser consultado.

## Atualização das FAQs (Passo a Passo)

Este projeto suporta um repositório canônico de FAQs no banco de dados para aumentar a qualidade e a consistência das respostas informativas do agente.

### Opção recomendada (fonte canônica em JSON)

- Arquivo padrão no repositório: `zanotti_faq_rag.json` (na raiz). Ele contém uma lista de objetos com os campos: `id`, `category`, `primary_question`, `alt_questions`, `answer`, `links`, `tags`, `status`.
- O pipeline importa automaticamente esse arquivo antes de gerar os embeddings se ele existir (ou quando `IMPORT_FAQS_JSON=true`). Opcionalmente, você pode definir o caminho via `FAQS_JSON_PATH`.

1) Defina (opcional) as variáveis de ambiente:
   - `IMPORT_FAQS_JSON=true` (padrão)
   - `FAQS_JSON_PATH=/caminho/para/seu/arquivo.json` (padrão: `./zanotti_faq_rag.json`)

2) Execute o pipeline normalmente:
```bash
docker compose exec app scripts/run_pipeline.py
```

3) O indexador (`run_embedding_generator.py`) já processa a tabela `faqs` e cria os chunks/embeddings.

4) Verificações úteis no banco:
   - `SELECT COUNT(*) FROM faqs;`
   - `SELECT COUNT(*) FROM document_chunks WHERE parent_table='faqs';`

Observações:
- O importador mapeia `primary_question` → `faqs.question`; `answer` (+ "Variações de busca" com `alt_questions`) → `faqs.answer_text`; primeiro link de `links` → `faqs.source_url`; `tags` (separadas por `;`) → `faqs.tags`; `status` = `ok` → `published` e `needs_input` → `draft`.
- O arquivo `data/` não é necessário para FAQs; mantenha o JSON versionado na raiz do repositório ou em um caminho configurado.

### Opção alternativa (DOCX)

O fluxo abaixo permite importar/atualizar as FAQs a partir de um arquivo `.docx` e indexá‑las no RAG.

Pré‑requisitos
- Dependência no contêiner: `python-docx`. Se não estiver presente na imagem, adicione a dependência ao projeto e reconstrua a imagem.
  - Usando uv: `uv add python-docx`
  - Atualize o lockfile: `uv lock`
  - Rebuild: `docker compose up --build -d`

1) Criar/verificar a tabela `faqs` (apenas na primeira vez)
- `docker compose exec app python scripts/setup_faqs_schema.py`
  - Saída esperada: "Tabela 'faqs' criada/verificada com sucesso."

2) Disponibilizar o arquivo .docx no contêiner
- Opção recomendada (volume persistente):
  - Coloque o arquivo no host em `./data/faqs.docx`.
  - Adicione no `docker-compose.yml` do serviço `app`:
    - `volumes:`
    - `  - ./data:/app/data`
  - Suba novamente: `docker compose up -d --build`
- Opção rápida (cópia pontual):
  - `docker compose exec app mkdir -p /app/data`
  - `docker cp ./data/faqs.docx trama_vision_app:/app/data/faqs.docx`

3) Importar as FAQs do .docx
- `docker compose exec app python scripts/import_faqs_from_docx.py /app/data/faqs.docx`
- O importador interpreta cada linha que termina com `?` como uma pergunta; os parágrafos seguintes (até a próxima pergunta) formam a resposta.
- Saída esperada: "Importadas/atualizadas N FAQs."

4) Indexar para o RAG (embeddings/chunks)
- `docker compose exec app python scripts/run_embedding_generator.py`
- Verifique no log a seção "Processando faqs" com o total de chunks inseridos.

5) Testar rapidamente pela API
- Health: `curl -s http://localhost:8000/health`
- Pergunta de FAQ: `curl -s -X POST http://localhost:8000/chat -H "X-API-Key: ${TRAMA_API_TOKEN}" -H 'Content-Type: application/json' -d '{"text":"[sua pergunta de FAQ]","session_id":"sess-faq"}'`
- Comparativo (FAQ + Blog + Produtos): `curl -s -X POST http://localhost:8000/chat -H "X-API-Key: ${TRAMA_API_TOKEN}" -H 'Content-Type: application/json' -d '{"text":"Qual a diferença entre Jaraguá e Savana?","session_id":"sess-comp"}'`

6) Como atualizar as FAQs futuramente
- Atualize o arquivo `./data/faqs.docx` (ou copie novamente para `/app/data/faqs.docx`).
- Reimporte: `docker compose exec app python scripts/import_faqs_from_docx.py /app/data/faqs.docx`
- Reindexe: `docker compose exec app python scripts/run_embedding_generator.py`

Troubleshooting
- "PackageNotFoundError" ao importar o .docx: confirme o caminho (`/app/data/faqs.docx`) e que o arquivo é DOCX válido (não .doc).
- "python-docx não instalado": inclua a dependência e reconstrua a imagem (ver Pré‑requisitos).
- Sem respostas novas no chat: garanta que o indexador rodou após a importação (passo 4) e confira contagens no DB:
  - `SELECT COUNT(*) FROM faqs;`
  - `SELECT COUNT(*) FROM document_chunks WHERE parent_table='faqs';`
