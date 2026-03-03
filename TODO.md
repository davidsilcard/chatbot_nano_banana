# Plano de Ação: Trama-Vision

Este documento acompanha o progresso do projeto Trama-Vision, baseado no `PLANO_ORIGINAL.md`.

## Legenda
- ✅ **Concluído**
- ⏳ **Em Andamento**
- 🚧 **Pendente**

---

### Fase 0: Configuração do Ambiente de Desenvolvimento

**Objetivo:** Criar um ambiente de desenvolvimento padronizado e isolado usando Docker.

- ✅ **Etapa 0.1: Criação do Dockerfile**
  - *Status:* Concluído. O `Dockerfile` está configurado para criar a imagem da aplicação.

- ✅ **Etapa 0.2: Orquestração com Docker Compose**
  - *Status:* Concluído. O `docker-compose.yml` orquestra os contêineres da aplicação e do banco de dados.

### Fase 1: Fundação e Coleta de Dados (A Base)

**Objetivo:** Ter uma cópia local, limpa e estruturada de todo o conhecimento relevante do site da Zanotti (blog e produtos).

- ✅ **Etapa 1.1: Mapeamento Detalhado dos Dados**
  - *Status:* Concluído. Os seletores CSS foram identificados e implementados nos scripts de scraping.

- ✅ **Etapa 1.2: Desenvolvimento do Scraper do Blog**
  - *Status:* Concluído. O script `src/scraping/blog_scraper.py` extrai os dados dos posts.

- ✅ **Etapa 1.3: Desenvolvimento do Scraper dos Produtos**
  - *Status:* Concluído. O script `src/scraping/product_scraper.py` extrai os dados das categorias e produtos.

- ✅ **Etapa 1.4: Limpeza e Armazenamento Inicial**
  - *Status:* Concluído. O script `run_data_cleaner.py` limpa o HTML e o `run_full_scraping.py` orquestra o salvamento direto no banco de dados.
  - *Nota:* A implementação com Scrapy foi aprimorada para salvar os dados diretamente no banco de dados através de um pipeline, eliminando a necessidade de arquivos JSON intermediários.

---

### Fase 2: Inteligência e Conhecimento (Construção do RAG)

**Objetivo:** Transformar os dados brutos em uma base de conhecimento que a IA possa consultar para responder perguntas de forma relevante e precisa.

- ✅ **Etapa 2.1: Configuração do Banco de Dados Vetorial**
  - *Status:* Concluído. O PostgreSQL com a extensão `pgvector` está configurado e as tabelas `blog_posts` e `products` foram criadas com colunas para `embedding`.

- ✅ **Etapa 2.2: Pipeline de Indexação (Embedding)**
  - *Status:* Concluído. O script `run_embedding_generator.py` lê os dados do banco, gera os vetores com `multilingual-e5-small` e os armazena na tabela correspondente.

- ✅ **Etapa 2.3: Implementação da Lógica de Busca Híbrida**
  - *Status:* Concluído. A classe `HybridSearch` foi implementada e validada.

---

### Fase 3: A Magia Visual (Visão e Edição de Imagem)

**Objetivo:** Criar um serviço que realiza a edição "mostra-como-fica" utilizando exclusivamente a API do Gemini.

- ✅ **Etapa 3.1: Encapsulamento da Função de Edição**
  - *Status:* Concluído. A classe `ImageProcessor` em `src/vision/image_processor.py` foi simplificada para usar apenas a API do Gemini, removendo todas as dependências de modelos locais (SAM, Stable Diffusion).

---

### Fase 4: Orquestração e API (O Sistema Nervoso Central)

**Objetivo:** Unir todas as partes (RAG, Visão, Edição) em uma lógica de conversação coerente, acessível via uma API.

- ✅ **Etapa 4.1: Estrutura da API com FastAPI**
  - *Status:* Concluído.
  - *Nota:* As dependências `fastapi` e `uvicorn` foram adicionadas. O arquivo `app/main.py` foi criado com um endpoint `/health`. A aplicação foi containerizada com sucesso usando Docker e Docker Compose, e o servidor Uvicorn inicia corretamente.

- 🚧 **Etapa 4.2: Implementação do Agente de Conversação**
  - *Status:* ⏳ **Em Andamento**
  - ✅ A estrutura de arquivos foi reorganizada (`src/api`, `src/agent`).
  - ✅ O endpoint `/chat` foi criado em `src/api/main.py`.
  - ✅ A integração com o módulo RAG (Fase 2) e com o LLM (Gemini) foi concluída e testada. O `AgentOrchestrator` já consegue buscar informações e gerar respostas conversacionais através do endpoint `/chat`.
  - ✅ O `ImageProcessor` (Fase 3) foi integrado ao `AgentOrchestrator` e o endpoint `/generate-preview` foi atualizado para uma interação baseada em texto, sem coordenadas.
  - *Próximo passo:* Refinar o `AgentOrchestrator` para gerenciar um estado de conversação, permitindo que ele apresente os produtos encontrados e entenda qual produto o usuário selecionou para a edição visual.
  - ✅ **Etapa 4.2.1: Implementar Gerenciador de Estado da Conversa:** Criado um mecanismo em memória (`SessionManager`) para armazenar o histórico e o contexto de cada sessão de usuário. A integração com o `AgentOrchestrator` e a API foi concluída.
  - ✅ **Etapa 4.2.2: Refatorar para LangChain**
    - *Status:* Concluído. A lógica de orquestração do agente foi totalmente migrada para LangChain, utilizando uma cadeia de agentes especialistas (Otimizador, Roteador, Formatador). O código está mais modular e flexível.

- ✅ **Etapa 4.3: Criação e Refinamento dos Endpoints**
  - *Status:* Concluído. Os endpoints `/chat`, `/select-product` e `/generate-preview` estão funcionais e integrados com a arquitetura LangChain.

---

### Fase 5 e 6: Interface, Implantação e Manutenção (Produção)

**Objetivo:** Disponibilizar o Trama-Vision para os usuários e garantir que ele continue funcionando.

- ✅ **Etapa 5.1: Desenvolvimento do Widget de Chat (Front-End)**
  - *Status:* Concluído. A página `frontend/chat.html` foi criada e está funcional, permitindo a interação completa com a API, incluindo exibição de produtos com múltiplas imagens, seleção e geração de prévias.
- ✅ **Etapa 6.1: Containerização com Docker**
- 🚧 **Etapa 6.2: Implantação na Nuvem**
- 🚧 **Etapa 6.3: Automação da Atualização**

---

### Cleanup e Melhorias (Ciclo atual)

- ✅ Remover duplicações/artefatos pesados
  - Excluído `models/multilingual-e5-small` e adicionado `models/` ao `.gitignore`.
  - Removido o diretório duplicado `zanotti_scraper/` fora de `src/` (se presente) e garantido ignore.
  - Limpeza de `__pycache__/` e `*.pyc` (mantidos fora do VCS).
- ✅ Interface de imagem unificada
  - `ImageProcessor.generate_preview` agora aceita `image_bytes` (ou URL como fallback) e o endpoint `/generate-preview` envia bytes do upload.
- ✅ Busca Híbrida com Reranker
  - Integrado reranqueamento com `FlagEmbedding (BAAI/bge-reranker-base)` de forma opcional (fallback no-op quando indisponível).
- ✅ Chunking por tokens
  - `scripts/run_embedding_generator.py` migrou para `RecursiveCharacterTextSplitter.from_tiktoken_encoder`.
- ✅ Docker Compose
  - Adicionado serviço `db` (pgvector) com healthcheck e overrides de `DB_HOST/DB_PORT` no serviço `app`.
- ✅ Documentação/Deps
  - Ajustado README para `uv export --frozen --no-dev --format requirements.txt --no-hashes --output-file requirements.txt`.
  - Removido script inexistente de export do `pyproject.toml`.
- ✅ Configurações e Automação
  - Centralização de configs com `pydantic-settings` em `src/config/settings.py`.
  - Makefile com alvos `export-reqs`, `test`, `run`.
- ✅ Testes adicionais
  - Adicionados testes de `HybridSearch` com retriever fake.
  - Pendente: testes do `LangChainAgent` (LLM mock) e do `/generate-preview` com stub de `ImageProcessor`.

---

### Blog → Produtos Relacionados (Conteúdo Primeiro)

- ⏳ Schemas e Formatador
  - Estender schema de saída (`ExtendedAgentAnswer`) com `blog_posts[]` (id, title, url, featured_image_url, summary, related_products[]).
  - Atualizar `final_answer` e prompt do formatador para gerar resumos e popular `blog_posts`.
- ⏳ Match on the fly (runtime)
  - Para cada blog em `blog_posts`, buscar 3–4 produtos similares com `HybridSearch` (`table_filter=products`) e anexar em `related_products`.
- ✅ UI (seções)
  - Renderizar duas seções no chat: “Artigos do Blog” e “Produtos”. Exibir resumo + botões “Ler matéria” e “Ver produtos relacionados”.
  - Expandir/colapsar lista de produtos relacionados por artigo.
- ⏳ Pipeline (opcional, performance)
  - Criar tabela `blog_product_relations (blog_post_id, product_id, score, created_at)`.
  - Job offline para calcular relações (vetorial + lexical) e preencher a tabela.
  - No agente, usar relações pré‑computadas quando disponíveis; fallback para runtime.
- ✅ Observabilidade
  - Logs com contagem/latência por match e filtros (AND lexical com stopwords leves).
  - Testes unitários para formatador e match de produtos por artigo.
