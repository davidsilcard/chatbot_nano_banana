import json
from typing import Dict, Any, List, Tuple, TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langchain_openai import ChatOpenAI

from src.agent.session_manager import ConversationState, session_manager
from src.utils.logger import get_logger
from .tools import ProductTools
from .specialist_agents import create_router_agent, create_formatter_agent, create_optimizer_agent
from .orchestration_graph import ConversationGraphOrchestrator, GraphChainAdapter
from src.config.settings import get_settings
from src.config.provider_policy import assert_openai_chat_model, assert_provider

logger = get_logger(__name__)


# Ferramenta de resposta final, agora decorada para ser usada explicitamente.
# Isso substitui a necessidade de forçar o `tool_choice` no LLM.


class LangChainAgent:
    """
    Uma implementação do agente de conversação usando o framework LangChain.
    """

    def __init__(self):
        """
        Inicializa o agente, o modelo, as ferramentas e o executor.
        """
        logger.info("Initializing LangChainAgent...")
        assert_provider("chat", "openai", component="LangChainAgent")

        # 1. Inicializar o Modelo (LLM)
        settings = get_settings()
        self.settings = settings
        api_key = settings.OPENAI_API_KEY
        if not api_key:
            logger.error("OPENAI_API_KEY environment variable is not set.")
            raise ValueError("OPENAI_API_KEY environment variable is not set")
        assert_openai_chat_model(settings.OPENAI_CHAT_MODEL, component="LangChainAgent")
        assert_openai_chat_model(settings.OPENAI_CHAT_FRIENDLY_MODEL, component="LangChainAgent")
        # Modelos: determinístico para otimização/roteamento e levemente criativo para formatação
        self.llm_deterministic = ChatOpenAI(model=settings.OPENAI_CHAT_MODEL, temperature=0, api_key=api_key)
        self.llm_friendly = ChatOpenAI(model=settings.OPENAI_CHAT_FRIENDLY_MODEL, temperature=0.3, api_key=api_key)

        # Recria a instância de ferramentas para ser usada pelos endpoints da API
        self.product_tools_instance = ProductTools()

        # 2. Criar os agentes especialistas
        self.optimizer_chain = create_optimizer_agent(
            self.llm_deterministic,
            product_tools=self.product_tools_instance,
        )
        self.router_executor = create_router_agent(
            self.llm_deterministic,
            product_tools=self.product_tools_instance,
        )
        self.formatter_chain, self.formatter_schema = create_formatter_agent(self.llm_friendly)

        # Debug: última query otimizada extraída
        self.last_optimized_query: str = ""

        # 3. Orquestração stateful em grafo (nós com estado explícito e retries)
        self.graph_orchestrator = ConversationGraphOrchestrator(
            optimizer_chain=self.optimizer_chain,
            router_executor=self.router_executor,
            formatter_chain=self.formatter_chain,
            extract_optimized_query=self._extract_optimized_query,
            compute_intent_flags=self._compute_intent_flags,
            resolve_selected_product=self._resolve_selected_product,
            log_optimizer_output=self._log_optimizer_output,
            log_router_output=self._log_router_output,
            log_formatter_input=self._log_formatter_input,
            max_optimize_retries=1,
            observability_enabled=settings.OBSERVABILITY_ENABLED,
            trace_export_path=settings.TRACE_EXPORT_JSONL_PATH,
            trace_slow_threshold_ms=settings.TRACE_SLOW_THRESHOLD_MS,
        )
        self.main_chain = GraphChainAdapter(self.graph_orchestrator)

        logger.info("LangChainAgent initialized successfully.")

    # Utilidades de compactação para reduzir tokens no LLM
    def _truncate(self, text: Any, n: int) -> str:
        s = str(text or "")
        return (s[: n - 3] + "...") if len(s) > n else s

    def _compute_intent_flags(self, query: Any) -> Dict[str, Any]:
        """Extrai sinais simples de intenção a partir do texto da query.
        Atualmente detecta perguntas comparativas para orientar o roteamento/formatador.
        """
        try:
            q = (str(query) or "").lower()
        except Exception:
            q = ""
        comparative_keywords = [
            "diferença", "diferenca", "comparar", "comparação", "comparacao", " vs ", "versus",
        ]
        import re
        pattern_between = re.compile(r"\bentre\s+.+\s+e\s+.+")
        is_comparative = any(k in q for k in comparative_keywords) or bool(pattern_between.search(q))

        measure_tokens = [
            "tamanho", "tamanhos", "medida", "medidas", "largura", "larguras",
            "nominal", "mm", "caracteristica", "características", "caracteristicas",
            "detalhe", "detalhes",
        ]
        has_measure_token = any(tok in q for tok in measure_tokens)
        has_mm_number = bool(re.search(r"\b\d+(?:[.,]\d+)?\s*mm\b", q))
        measure_followup = has_measure_token or has_mm_number

        return {"comparative": is_comparative, "measure_followup": measure_followup}

    def _compact_selected(self, sp: Dict[str, Any] | None) -> Dict[str, Any]:
        if not isinstance(sp, dict):
            return {}
        out: Dict[str, Any] = {}
        for k in ["id", "name", "title", "category"]:
            if k in sp:
                out[k] = sp[k]
        if sp.get("description_text"):
            out["description_text"] = self._truncate(sp.get("description_text"), 600)
        if sp.get("technical_data") and isinstance(sp.get("technical_data"), dict):
            compact_td = self._compact_technical_data(
                sp.get("technical_data"),
                max_measures=30,
                max_fields_per_measure=8,
                scalar_limit=240,
            )
            if compact_td:
                out["technical_data"] = compact_td
        return out

    def _compact_technical_data(
        self,
        technical_data: Any,
        *,
        max_measures: int,
        max_fields_per_measure: int,
        scalar_limit: int,
    ) -> Dict[str, Any]:
        if not isinstance(technical_data, dict):
            return {}
        td: Dict[str, Any] = technical_data
        compact_td: Dict[str, Any] = {}
        preferred_keys = [
            "Linha",
            "Composição",
            "Largura nominal",
            "Largura mínima",
            "Alongamento",
            "Medidas disponíveis",
        ]
        for key in preferred_keys:
            if key in td and td.get(key) is not None:
                compact_td[key] = self._truncate(td.get(key), scalar_limit)

        by_measure = td.get("Características por medida") or td.get("Caracteristicas por medida")
        if isinstance(by_measure, dict):
            measure_payload: Dict[str, Any] = {}
            for measure, values in list(by_measure.items())[:max_measures]:
                if isinstance(values, dict):
                    fields: Dict[str, Any] = {}
                    for idx, (field_name, field_value) in enumerate(values.items()):
                        if idx >= max_fields_per_measure:
                            break
                        fields[str(field_name)] = self._truncate(field_value, scalar_limit)
                    measure_payload[str(measure)] = fields
                else:
                    measure_payload[str(measure)] = self._truncate(values, scalar_limit)
            compact_td["Características por medida"] = measure_payload

        return compact_td

    def _compact_tool_output(
        self,
        raw: Any,
        max_products: int | None = 8,
        max_posts: int | None = 3,
        max_faqs: int | None = 4,
    ) -> Dict[str, Any]:
        products: list[Dict[str, Any]] = []
        posts: list[Dict[str, Any]] = []
        faqs: list[Dict[str, Any]] = []

        def _normalize_images(value: Any) -> list[str]:
            if isinstance(value, list):
                return [v for v in value if isinstance(v, str) and v]
            if isinstance(value, str) and value:
                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        return [v for v in parsed if isinstance(v, str) and v]
                except json.JSONDecodeError:
                    return [value]
                return [value]
            return []

        seen_product_ids: set[int] = set()

        if not isinstance(raw, list):
            return {"products": products, "blog_posts": posts, "faqs": faqs}
        for part in raw:
            if not isinstance(part, list):
                continue
            for item in part:
                if not isinstance(item, dict):
                    continue
                table = item.get("table")
                if table == "products" and (max_products is None or len(products) < max_products):
                    raw_pid = item.get("id")
                    try:
                        pid = int(raw_pid) if raw_pid is not None else None
                    except Exception:
                        pid = None
                    if pid is not None and pid in seen_product_ids:
                        continue
                    images = _normalize_images(item.get("image_urls"))
                    payload: Dict[str, Any] = {
                        "table": "products",
                        "id": pid if pid is not None else item.get("id"),
                        "name": item.get("name") or item.get("title"),
                        "category": item.get("category"),
                        "description": self._truncate(item.get("description") or item.get("description_text"), 320),
                        "description_text": self._truncate(item.get("description_text"), 420),
                        "technical_data": self._compact_technical_data(
                            item.get("technical_data"),
                            max_measures=12,
                            max_fields_per_measure=5,
                            scalar_limit=140,
                        ),
                        "featured_image_url": item.get("featured_image_url") or (images[0] if images else None),
                        "url": item.get("url") or item.get("product_url"),
                    }
                    products.append(payload)
                    if pid is not None:
                        seen_product_ids.add(pid)
                elif table == "blog_posts" and max_posts and len(posts) < max_posts:
                    posts.append(
                        {
                            "id": item.get("id"),
                            "title": item.get("name") or item.get("title"),
                            "featured_image_url": (item.get("image_urls") or [None])[0],
                            "summary": self._truncate(item.get("description"), 220),
                        }
                    )
                elif table == "faqs" and max_faqs and len(faqs) < max_faqs:
                    faqs.append(
                        {
                            "id": item.get("id"),
                            "question": item.get("question") or item.get("title"),
                            "summary": self._truncate(item.get("answer_text"), 180),
                        }
                    )
        return {"products": products, "blog_posts": posts, "faqs": faqs}

    def _resolve_selected_product(self, session_id: Any) -> Dict[str, Any]:
        """Resolve o produto selecionado da sessão (detalhado) ou retorna {}."""
        try:
            if not session_id:
                return {}
            state: ConversationState | None = session_manager.get_session(str(session_id))
            if not state or not state.selected_product:
                return {}
            sp = state.selected_product
            pid = None
            try:
                pid = int(sp.get("id")) if isinstance(sp, dict) else None
            except Exception:
                pid = None
            if pid is not None:
                details = self.product_tools_instance.get_product_details(pid)
                if isinstance(details, dict) and not details.get("error"):
                    return self._compact_selected(details)
            # fallback
            return self._compact_selected(sp) if isinstance(sp, dict) else {}
        except Exception:
            return {}

    def _log_optimizer_output(self, optimizer_output: Dict) -> Dict:
        logger.info(f"[OPTIMIZER AGENT] Saída bruta do LLM: {optimizer_output}")
        return optimizer_output

    def _extract_optimized_query(self, optimizer_output: Any) -> str:
        """Extrai a string da query otimizada de saída estruturada (com fallback legado)."""
        # Caminho novo: saída estruturada (Pydantic ou dict)
        try:
            if hasattr(optimizer_output, "optimized_query"):
                query = str(getattr(optimizer_output, "optimized_query") or "").strip()
                if query:
                    logger.info(f"[OPTIMIZER AGENT] Query Otimizada extraída (structured): '{query}'")
                    self.last_optimized_query = query
                    return query
            if isinstance(optimizer_output, dict):
                query = str(optimizer_output.get("optimized_query") or "").strip()
                if query:
                    logger.info(f"[OPTIMIZER AGENT] Query Otimizada extraída (dict): '{query}'")
                    self.last_optimized_query = query
                    return query
        except Exception:
            pass

        # Fallback legado: tool_calls
        additional_kwargs = getattr(optimizer_output, "additional_kwargs", {}) or {}
        tool_calls = additional_kwargs.get("tool_calls", [])
        if not tool_calls:
            logger.warning("[OPTIMIZER AGENT] O LLM não retornou query otimizada.")
            self.last_optimized_query = ""
            return ""

        try:
            first_tool_call = tool_calls[0]
            if first_tool_call.get("function", {}).get("name") == "OptimizedQuery":
                args = json.loads(first_tool_call["function"]["arguments"])
                query = args.get("optimized_query", "")
                logger.info(f"[OPTIMIZER AGENT] Query Otimizada extraída: '{query}'")
                self.last_optimized_query = query
                return query
        except (json.JSONDecodeError, IndexError, KeyError) as e:
            logger.error(f"[OPTIMIZER AGENT] Erro ao extrair a query otimizada: {e}", exc_info=True)

        logger.warning("[OPTIMIZER AGENT] Não foi possível extrair a query otimizada. Usando fallback de string vazia.")
        self.last_optimized_query = ""
        return ""

    def _coerce_formatter_answer(self, response: Any):
        """
        Converte a resposta do formatador para `self.formatter_schema`.
        Prioriza saída estruturada e mantém fallback legado via tool_calls.
        """
        # Caminho novo: saída estruturada direta (Pydantic ou dict)
        try:
            if isinstance(response, dict):
                return self.formatter_schema.model_validate(response)
            if hasattr(response, "model_dump"):
                return self.formatter_schema.model_validate(response.model_dump())
        except Exception as e:
            logger.error("Falha ao validar saída estruturada do formatador: %s", e, exc_info=True)

        # Fallback legado: argumentos de tool_call `final_answer`
        try:
            additional_kwargs = getattr(response, "additional_kwargs", {}) or {}
            tool_calls = additional_kwargs.get("tool_calls", [])
            if not tool_calls or tool_calls[0].get("function", {}).get("name") != "final_answer":
                return None
            tool_args = json.loads(tool_calls[0]["function"]["arguments"])
            return self.formatter_schema.model_validate(tool_args)
        except Exception as e:
            logger.error("Falha ao validar saída legada do formatador: %s", e, exc_info=True)
            return None

    def _log_router_output(self, router_output: Dict) -> Dict:
        logger.debug(f"[ROUTER AGENT] Saída do executor da ferramenta: {router_output}")
        return router_output

    def _log_formatter_input(self, formatter_input: Dict) -> Dict:
        # Oculta objetos complexos para um log mais limpo e compacta os dados pesados
        clean_input = {k: v for k, v in formatter_input.items() if k not in ["optimized_query_obj", "tool_results"]}
        compact_rto = self._compact_tool_output(
            formatter_input.get("raw_tool_output"),
            max_products=6,
            max_posts=2,
            max_faqs=4,
        )
        formatter_input["raw_tool_output"] = compact_rto
        clean_input["raw_tool_output"] = compact_rto
        # Propaga intent_flags para o prompt do formatador
        try:
            clean_input["intent_flags"] = formatter_input.get("intent_flags", {})
        except Exception:
            clean_input["intent_flags"] = {}
        # Injeta detalhes do produto selecionado (sempre define a chave, mesmo vazia)
        try:
            sid = formatter_input.get("session_id")
            selected_details: Dict[str, Any] | None = None
            if sid:
                state: ConversationState | None = session_manager.get_session(str(sid))
                if state and state.selected_product:
                    sp = state.selected_product
                    pid = None
                    try:
                        pid = int(sp.get("id")) if isinstance(sp, dict) else None
                    except Exception:
                        pid = None
                    if pid is not None:
                        details = self.product_tools_instance.get_product_details(pid)
                        if isinstance(details, dict) and not details.get("error"):
                            selected_details = details
                        else:
                            selected_details = sp
                    else:
                        selected_details = sp
            # Sempre injeta a variável esperada pelo prompt
            compact_selected = self._compact_selected(selected_details or {})
            formatter_input["selected_product"] = compact_selected
            clean_input["selected_product"] = compact_selected

            # Follow-up por medida/tamanho deve ficar ancorado no produto selecionado.
            try:
                intent_flags = formatter_input.get("intent_flags", {}) or {}
                selected_id_raw = compact_selected.get("id")
                selected_id = int(selected_id_raw) if selected_id_raw is not None else None
                if intent_flags.get("measure_followup") and selected_id is not None:
                    current_products = list((compact_rto or {}).get("products", []) or [])
                    filtered_products = [p for p in current_products if p.get("id") == selected_id]

                    if not filtered_products and isinstance(selected_details, dict):
                        images = selected_details.get("image_urls")
                        if isinstance(images, str):
                            try:
                                parsed_images = json.loads(images)
                                images = parsed_images if isinstance(parsed_images, list) else [images]
                            except Exception:
                                images = [images]
                        if not isinstance(images, list):
                            images = []
                        filtered_products = [
                            {
                                "table": "products",
                                "id": selected_id,
                                "name": selected_details.get("name") or selected_details.get("title"),
                                "category": selected_details.get("category"),
                                "description": selected_details.get("description") or selected_details.get("description_text"),
                                "description_text": selected_details.get("description_text"),
                                "technical_data": selected_details.get("technical_data"),
                                "image_urls": images,
                                "featured_image_url": selected_details.get("featured_image_url") or (images[0] if images else None),
                                "url": selected_details.get("url") or selected_details.get("product_url"),
                            }
                        ]

                    compact_rto["products"] = filtered_products
                    formatter_input["raw_tool_output"] = compact_rto
                    clean_input["raw_tool_output"] = compact_rto
            except Exception as e:
                logger.warning("Falha ao filtrar contexto por selected_product no formatter: %s", e)
        except Exception as e:
            # Garante a presença da chave mesmo em caso de erro
            formatter_input["selected_product"] = {}
            clean_input["selected_product"] = {}
            logger.warning("Falha ao injetar selected_product no formatter: %s", e)

        logger.debug(f"[FORMATTER AGENT] Recebendo dados para formatação: {clean_input}")
        return formatter_input

    async def process_query(self, query: str, session_id: str) -> Dict[str, Any]:
        """Processa uma consulta do usuário usando a cadeia de agentes LangChain."""
        logger.info("=" * 80)
        logger.info(f"Iniciando processamento para a query: '{query}' (Sessão: {session_id})")
        state: ConversationState = session_manager.get_or_create_session(session_id)

        # Converte nosso histórico para o formato de mensagens do LangChain (limita o histórico para reduzir tokens)
        chat_history = []
        recent_history = state.chat_history[-6:]  # últimos 6 turnos
        for msg in recent_history:
            role = msg.get("role")
            content = msg.get("content", "")
            if role == "user":
                chat_history.append(HumanMessage(content=content))
            elif role in ["assistant", "model"]:
                chat_history.append(AIMessage(content=content))

        # Invoca a cadeia principal
        response = await self.main_chain.ainvoke(
            {
                "input": query,
                "optimized_query": "",  # Inicializa para o executor
                "chat_history": chat_history,
                "session_id": session_id,
            }
        )
        logger.debug(f"[FORMATTER AGENT] Resposta bruta do LLM: {response}")
        try:
            trace_summary = getattr(self.graph_orchestrator, "last_trace_summary", {}) or {}
            if trace_summary:
                logger.info(
                    "[TRACE] sessão=%s trace_id=%s total_ms=%s status=%s",
                    session_id,
                    trace_summary.get("trace_id"),
                    trace_summary.get("total_duration_ms"),
                    trace_summary.get("status"),
                )
        except Exception:
            pass

        state.chat_history.append({"role": "user", "content": query})

        agent_answer = self._coerce_formatter_answer(response)
        if agent_answer is None:
            logger.warning("Saída inesperada do agente formatador: %s. Retornando resposta padrão.", response)
            return {"text": "Desculpe, ocorreu um erro ao processar sua resposta."}
        logger.debug(f"[FORMATTER AGENT] Resposta validada: {agent_answer.model_dump_json(indent=2)}")

        final_text = agent_answer.introductory_sentence

        # Prepara a resposta estruturada que será retornada para a API
        structured_response: Dict[str, Any] = {"text": final_text.strip()}
        # Inclui explicação quando fornecida pelo formatter
        try:
            expl = getattr(agent_answer, "explanation", None)
            if expl:
                structured_response["explanation"] = str(expl).strip()
        except Exception:
            pass
        # Inclui sugestões de próximas perguntas (quando houver)
        try:
            sq = getattr(agent_answer, "suggested_questions", None)
            if sq:
                structured_response["suggested_questions"] = [str(s).strip() for s in sq if str(s).strip()]
        except Exception:
            pass
        structured_response["products"] = (
            [p.model_dump() for p in (getattr(agent_answer, "found_products", None) or [])]
        )

        # Inclui artigos adicionais que linkam o produto selecionado (se houver)
        selected_pid: int | None = None
        try:
            if state.selected_product and state.selected_product.get("id") is not None:
                selected_pid = int(state.selected_product.get("id"))
        except Exception:
            selected_pid = None

        # Produtos relacionados preferindo os explicitamente linkados no artigo
        blog_posts_out: List[Dict[str, Any]] = []
        try:
            blog_items = getattr(agent_answer, "blog_posts", None) or []
            # Augmenta com posts que linkam o produto selecionado
            if selected_pid is not None:
                try:
                    extra_posts_raw = self.product_tools_instance.retriever.get_blog_posts_linking_product(selected_pid, limit=2)
                except Exception:
                    extra_posts_raw = []
                extra_posts: List[Dict[str, Any]] = []
                for r in extra_posts_raw:
                    m = r.get("metadata", {})
                    extra_posts.append({
                        "id": m.get("id"),
                        "title": m.get("title"),
                        "url": m.get("url"),
                        "featured_image_url": m.get("featured_image_url"),
                        "summary": m.get("content_text"),
                    })
                if extra_posts:
                    # Dedup por id/url
                    seen_keys = set()
                    temp = []
                    for it in blog_items:
                        key = it.id if hasattr(it, "id") else (it.get("id") if isinstance(it, dict) else None)
                        if key is None:
                            key = (it.url if hasattr(it, "url") else (it.get("url") if isinstance(it, dict) else None))
                        seen_keys.add(key)
                        temp.append(it)
                    for ep in extra_posts:
                        key = ep.get("id") or ep.get("url")
                        if key in seen_keys:
                            continue
                        # Converte para o mesmo esquema do BlogItem do formatter
                        try:
                            from src.agent.output_schemas import BlogItem
                            temp.append(BlogItem(**ep))
                        except Exception:
                            temp.append(ep)
                        seen_keys.add(key)
                    # Limita total de artigos ao máximo desejado
                    MAX_BLOG = 2
                    blog_items = temp[:MAX_BLOG]
            precomputed_hits = 0
            fallback_hits = 0
            for item in blog_items:
                b = item.model_dump()
                blog_id = None
                try:
                    blog_id = int(b.get("id"))
                except Exception:
                    blog_id = None

                normalized_related = []
                used_source = "links_html"
                # 1) produtos linkados diretamente no HTML do artigo (preferido)
                if blog_id is not None:
                    try:
                        linked_raw = self.product_tools_instance.retriever.get_products_linked_in_blog_post(blog_id, limit=8)
                    except Exception:
                        linked_raw = []
                    normalized_related = self.product_tools_instance._validate_and_normalize_results(linked_raw)

                # 2) relações pré-computadas
                if not normalized_related and blog_id is not None:
                    pre = self.product_tools_instance.retriever.get_related_products_for_blog(blog_id, limit=4)
                    if pre:
                        raw_like = []
                        for row in pre:
                            raw_like.append({
                                "id": row.get("id"),
                                "table": "products",
                                "description": row.get("description_text"),
                                "metadata": row,
                            })
                        normalized_related = self.product_tools_instance._validate_and_normalize_results(raw_like)
                        used_source = "precomputed"
                        precomputed_hits += 1 if normalized_related else 0

                # 3) fallback: similaridade textual
                if not normalized_related:
                    try:
                        post_row = self.product_tools_instance.retriever.get_by_id("blog_posts", blog_id) if blog_id else None
                        text_query = (post_row or {}).get("content_text") or b.get("summary") or b.get("title")
                    except Exception:
                        text_query = b.get("summary") or b.get("title")

                    related = self.product_tools_instance.hybrid_search.search(
                        query=text_query or "",
                        top_k=4,
                        table_filter="products",
                    )
                    normalized_related = self.product_tools_instance._validate_and_normalize_results(related)
                    used_source = "fallback"
                    fallback_hits += 1 if normalized_related else 0

                logger.info("[BLOG RELATION] blog_post_id=%s source=%s related=%s", blog_id, used_source, len(normalized_related))
                b["related_products"] = normalized_related
                blog_posts_out.append(b)

            if blog_items:
                logger.info("[BLOG RELATION] resumo: precomputed=%s fallback=%s", precomputed_hits, fallback_hits)
        except Exception as e:
            logger.warning("Falha no match on the fly de produtos relacionados para blog: %s", e)

        if blog_posts_out:
            structured_response["blog_posts"] = blog_posts_out
        selected_product_details: Dict[str, Any] | None = None

        # TODO: A lógica de `select_product` e `generate_product_preview` precisará ser
        # integrada a esta nova arquitetura de cadeia.

        # Filtro por IDs já exibidos e fallback "mostrar mais"
        try:
            shown_ids = set(getattr(state, "shown_product_ids", []) or [])
        except Exception:
            shown_ids = set()

        # Filtra lista principal de produtos
        products_list = structured_response.get("products") or []
        filtered_products = [p for p in products_list if isinstance(p, dict) and p.get("id") not in shown_ids]

        # Se usuário pedir "mais" e restar pouco após o filtro, buscar mais evitando repetição
        lowered = (query or "").lower()
        asks_more = any(k in lowered for k in ["mais", "outros", "outras", "outro", "mostrar mais", "outros tipos", "mais tipos"])  # heurística simples
        if asks_more and len(filtered_products) < 3:
            try:
                extra_query = self.last_optimized_query or query
                extra = self.product_tools_instance.hybrid_search.search(
                    query=extra_query,
                    top_k=16,
                    table_filter="products",
                )
                extra_norm = self.product_tools_instance._validate_and_normalize_results(extra)
                extra_filtered = [p for p in extra_norm if p.get("id") not in shown_ids]
                target = 12
                for p in extra_filtered:
                    if len(filtered_products) >= target:
                        break
                    filtered_products.append(p)
            except Exception as e:
                logger.warning("Fallback 'mostrar mais' falhou: %s", e)

        # Enriquecimento leve para garantir miniaturas: repõe image_urls completos a partir do banco
        enriched_products: List[Dict[str, Any]] = []
        for p in filtered_products:
            try:
                pid = int(p.get("id")) if p.get("id") is not None else None
            except Exception:
                pid = None
            if pid is None:
                enriched_products.append(p)
                continue
            try:
                full = self.product_tools_instance.get_product_details(pid)
                if isinstance(full, dict) and not full.get("error"):
                    # Se image_urls estiver ausente ou com 1 item, substitui pelo conjunto completo do DB
                    cur_imgs = p.get("image_urls") if isinstance(p.get("image_urls"), list) else []
                    db_imgs = full.get("image_urls") if isinstance(full.get("image_urls"), list) else []
                    if len(cur_imgs or []) <= 1 and db_imgs:
                        p["image_urls"] = db_imgs
                    if not p.get("url") and full.get("url"):
                        p["url"] = full.get("url")
                    if not p.get("link") and full.get("link"):
                        p["link"] = full.get("link")
                    if not p.get("slug") and full.get("slug"):
                        p["slug"] = full.get("slug")
            except Exception:
                pass
            enriched_products.append(p)

        # Produtos enriquecidos para resposta (mantém ordem após deduplicação)
        structured_response["products"] = enriched_products
        structured_response.setdefault("products_count", len(enriched_products))

        # Heurística: se for uma pergunta informativa sobre o produto selecionado, não liste produtos extras
        def _is_informative(q: str) -> bool:
            ql = (q or "").lower()
            keywords = [
                "qualidade", "durabilidade", "resist", "acabamento",
                "composi", "material", "materiais", "tecido",
                "como usar", "aplica", "onde usar",
                "diferença", "comparar", "comparação",
                "manuten", "lavagem", "cuidados",
                "seguran", "conforto",
                "falar mais", "me diga mais", "detalhe", "detalhes",
                "saber mais", "saiba mais", "mais sobre", "quero saber mais",
                "opini", "é bom para", "ficaria bom", "indicado para",
                "sobre este produto", "sobre esse produto",
            ]
            return any(k in ql for k in keywords)

        try:
            has_selected = bool(state.selected_product)
        except Exception:
            has_selected = False

        if has_selected and _is_informative(query):
            # Mantém explanation e blog (se houver), mas não lista produtos
            structured_response["products"] = []
            # Remove botões de "produtos relacionados" nos cards de blog
            try:
                for b in structured_response.get("blog_posts", []) or []:
                    b["related_products"] = []
            except Exception:
                pass
            # Não mostrar artigos quando o usuário quer uma opinião sobre o produto
            structured_response["blog_posts"] = []

        # Proatividade em pedidos de cor: informa disponibilidade e sugere ação
        def _normalize_color_name(name: str) -> str:
            return (name or "").strip().lower().replace("-", " ").replace("_", " ")

        def _extract_requested_color(q: str) -> str | None:
            ql = (q or "").lower()
            # Lista básica de cores (pode ser expandida conforme o catálogo)
            color_list = [
                "branco", "off white", "off-white", "ivory", "marfim",
                "preto", "verde", "vermelho", "azul", "azul marinho", "bege",
                "rosa", "nude", "cinza", "prata", "dourado", "amarelo",
                "roxo", "lilás", "laranja", "marrom", "bordô", "vinho",
                "fúcsia", "pink", "turquesa", "grafite", "chumbo", "creme",
            ]
            for c in color_list:
                if c in ql:
                    return c
            # Padrões comuns: "na cor X", "em X"
            import re
            m = re.search(r"na cor\s+([\w\- ]+)", ql)
            if m:
                cand = m.group(1).strip()
                return cand
            return None

        def _color_message_for_selected(
            color_query: str | None,
        ) -> tuple[str | None, List[Dict[str, Any]], List[Dict[str, Any]]]:
            if not color_query:
                return None, [], []
            try:
                if not state.selected_product or not state.selected_product.get("id"):
                    return None, [], []
                pid = int(state.selected_product.get("id"))
            except Exception:
                return None, [], []
            try:
                details = self.product_tools_instance.get_product_details(pid)
                colors = details.get("colors") if isinstance(details, dict) else None
                if not colors or not isinstance(colors, list):
                    return None, [], []

                import colorsys

                def hex_to_hsv(hexcode: str) -> tuple[float, float, float] | None:
                    hx = hexcode.lstrip("#")
                    if len(hx) != 6:
                        return None
                    r = int(hx[0:2], 16) / 255.0
                    g = int(hx[2:4], 16) / 255.0
                    b = int(hx[4:6], 16) / 255.0
                    return colorsys.rgb_to_hsv(r, g, b)

                palette_hsv: List[Tuple[Dict[str, Any], Tuple[float, float, float] | None]] = []
                for item in colors:
                    if not isinstance(item, dict):
                        continue
                    hsv = hex_to_hsv(str(item.get("hex") or ""))
                    palette_hsv.append((item, hsv))

                cq = _normalize_color_name(color_query)
                aliases = {
                    "offwhite": "off white",
                    "off-white": "off white",
                    "off white": "off white",
                }
                cq = aliases.get(cq, cq)

                def hue_distance(h1: float, h2: float) -> float:
                    diff = abs(h1 - h2)
                    return min(diff, 1 - diff)

                # Match exato por nome
                for item, hsv in palette_hsv:
                    if _normalize_color_name(item.get("name") or "") == cq:
                        def score_against(base: Tuple[float, float, float] | None, target_item: Tuple[Dict[str, Any], Tuple[float, float, float] | None]) -> float:
                            _, hsv_candidate = target_item
                            if not base or not hsv_candidate:
                                return 999.0
                            h, s, v = hsv_candidate
                            bh, bs, bv = base
                            return hue_distance(h, bh) * 3 + abs(s - bs) * 1.2 + abs(v - bv) * 0.8

                        base_hsv = hsv
                        ordered_pairs: List[Tuple[float, Dict[str, Any]]] = []
                        for other_item, other_hsv in palette_hsv:
                            if other_item is item:
                                continue
                            ordered_pairs.append((score_against(base_hsv, (other_item, other_hsv)), other_item))
                        ordered_pairs.sort(key=lambda x: x[0])
                        suggestions_items = [it for _, it in ordered_pairs[:3]]
                        sug_text = ", ".join([str(it.get("name")) for it in suggestions_items if it.get("name")])
                        extra = f" Sugestões próximas: {sug_text}." if sug_text else ""
                        # Reordena para colocar a cor exata seguida das mais próximas
                        reordered_palette: List[Dict[str, Any]] = [item] + [it for _, it in ordered_pairs]
                        return (
                            f"Boa notícia: este produto possui a cor '{color_query}'.{extra} Quer que eu gere uma prévia nessa cor agora mesmo?",
                            reordered_palette,
                            suggestions_items,
                        )

                generic_targets = {
                    "verde": (130, 0.5, 0.7),
                    "azul": (210, 0.5, 0.7),
                    "vermelho": (0, 0.6, 0.7),
                    "amarelo": (55, 0.5, 0.9),
                    "rosa": (330, 0.3, 0.9),
                    "roxo": (275, 0.4, 0.6),
                    "lilás": (285, 0.2, 0.8),
                    "turquesa": (175, 0.4, 0.8),
                    "bege": (35, 0.2, 0.9),
                    "marrom": (25, 0.6, 0.5),
                    "nude": (30, 0.2, 0.8),
                    "cinza": (0, 0.05, 0.6),
                    "grafite": (210, 0.1, 0.3),
                    "branco": (0, 0.0, 0.98),
                    "preto": (0, 0.0, 0.05),
                }
                target = generic_targets.get(cq)

                suggestions: List[Dict[str, Any]]
                if target:
                    ordered: List[Tuple[float, Dict[str, Any]]] = []
                    for item, hsv in palette_hsv:
                        if not hsv:
                            score = 999
                        else:
                            h, s, v = hsv
                            th, ts, tv = target
                            score = hue_distance(h, th / 360.0) * 3 + abs(s - ts) * 1.2 + abs(v - tv) * 0.8
                        ordered.append((score, item))
                    ordered.sort(key=lambda x: x[0])
                    reordered = [item for _, item in ordered]
                    suggestions = [item for _, item in ordered[:3]]
                else:
                    reordered = [item for item, _ in palette_hsv]
                    suggestions = reordered[:3]

                preview_names = [item.get("name") for item in reordered[:5] if item.get("name")]
                preview = ", ".join(preview_names)
                suggestions_names = [item.get("name") for item in suggestions if item.get("name")]
                sug_text = ", ".join(suggestions_names)
                suggestion_clause = f" Sugestões: {sug_text}." if sug_text else ""
                return (
                    f"Atualmente, não temos '{color_query}' para este produto.{suggestion_clause} Cores mais próximas no catálogo: {preview}. "
                    f"Quer testar alguma dessas cores em uma prévia?",
                    reordered,
                    suggestions,
                )
            except Exception:
                return None, colors or [], []

        def _apply_palette_payload(
            palette_raw: List[Dict[str, Any]] | None,
            suggested_items: List[Dict[str, Any]] | None,
        ) -> tuple[list[Dict[str, Any]], list[str]]:
            palette_payload: List[Dict[str, Any]] = []
            suggestions: List[str] = []
            suggested_set = {id(item) for item in (suggested_items or [])}
            for idx, item in enumerate((palette_raw or [])[:24]):
                if not isinstance(item, dict):
                    continue
                nm = str(item.get("name") or "").strip()
                hx = str(item.get("hex") or "").strip()
                if not nm:
                    continue
                payload_entry = {"name": nm, "hex": hx}
                if id(item) in suggested_set or (not suggested_set and idx < 3):
                    payload_entry["suggested"] = True
                    suggestions.append(nm)
                palette_payload.append(payload_entry)
            return palette_payload, suggestions

        def _is_color_query(text: str | None) -> bool:
            if not text:
                return False
            lowered = text.lower()
            keywords = [
                " cor ",
                " cores",
                "paleta",
                "palheta",
                "tonalidade",
                "tonalidades",
                "color",
            ]
            if any(kw in lowered for kw in keywords):
                return True
            # também cobre padrões como "qual cor" ou "quais cores"
            return any(pattern in lowered for pattern in ["qual a cor", "qual cor", "quais as cores", "quais cores"])

        class ColorIntentContext(TypedDict, total=False):
            has_intent: bool
            requested_color: str | None
            palette: List[Dict[str, Any]]
            suggestions: List[str]
            message: str | None

        try:
            color_req = _extract_requested_color(query)
        except Exception:
            color_req = None

        color_ctx: ColorIntentContext = {
            "has_intent": False,
            "requested_color": color_req,
            "palette": [],
            "suggestions": [],
            "message": None,
        }

        try:
            if color_req:
                msg, palette_raw, suggested_items = _color_message_for_selected(color_req)
                if msg:
                    payload, suggs = _apply_palette_payload(palette_raw, suggested_items)
                    if payload:
                        color_ctx.update(
                            {
                                "has_intent": True,
                                "message": msg,
                                "palette": payload,
                                "suggestions": suggs,
                            }
                        )
        except Exception:
            pass

        if not color_ctx["palette"]:
            try:
                if state.selected_product and state.selected_product.get("id"):
                    pid3 = int(state.selected_product.get("id"))
                    det3 = self.product_tools_instance.get_product_details(pid3)
                    if isinstance(det3, dict) and not det3.get("error"):
                        selected_product_details = det3
                    else:
                        selected_product_details = None
                    cols3 = det3.get("colors") if isinstance(det3, dict) else None
                    payload, suggs = _apply_palette_payload(cols3 if isinstance(cols3, list) else [], None)
                    if payload:
                        color_ctx["palette"] = payload
                        if suggs:
                            color_ctx.setdefault("suggestions", []).extend(suggs)
            except Exception:
                pass

        if selected_product_details is None:
            try:
                if state.selected_product and state.selected_product.get("id"):
                    pid_fallback = int(state.selected_product.get("id"))
                    details_fallback = self.product_tools_instance.get_product_details(pid_fallback)
                    if isinstance(details_fallback, dict) and not details_fallback.get("error"):
                        selected_product_details = details_fallback
            except Exception:
                selected_product_details = None

        if not color_ctx.get("has_intent") and _is_color_query(query):
            color_ctx["has_intent"] = True

        if color_ctx.get("has_intent") and color_ctx["palette"]:
            structured_response["color_options"] = color_ctx["palette"]
            if color_ctx.get("suggestions"):
                structured_response["color_suggestions"] = color_ctx["suggestions"][:3]
            structured_response.pop("explanation", None)
            structured_response["blog_posts"] = []
            structured_response["products"] = []

            suggestions_text = ", ".join(color_ctx.get("suggestions", [])[:3])
            intro = structured_response.get("text") or ""
            if color_ctx.get("message"):
                intro = color_ctx["message"].strip()
            elif color_ctx.get("suggestions"):
                intro = f"Vamos explorar as opções de cores disponíveis. Sugestões: {suggestions_text}."
            else:
                intro = "Segue a paleta de cores disponível para este produto."
            structured_response["text"] = intro.strip()
        else:
            structured_response.pop("color_options", None)
            structured_response.pop("color_suggestions", None)

        try:
            if state.selected_product:
                sp_state = state.selected_product if isinstance(state.selected_product, dict) else {}
                sp_payload: Dict[str, Any] = {
                    "id": sp_state.get("id"),
                    "name": sp_state.get("name") or sp_state.get("title"),
                }
                if selected_product_details:
                    if selected_product_details.get("image_urls"):
                        sp_payload["image_urls"] = selected_product_details.get("image_urls")
                    if selected_product_details.get("slug"):
                        sp_payload["slug"] = selected_product_details.get("slug")
                if "image_urls" not in sp_payload and sp_state.get("image_urls"):
                    sp_payload["image_urls"] = sp_state.get("image_urls")
                image_index_raw = sp_state.get("selected_image_index")
                if image_index_raw is not None:
                    try:
                        sp_payload["selected_image_index"] = int(image_index_raw)
                    except Exception:
                        sp_payload["selected_image_index"] = image_index_raw
                structured_response["selected_product"] = sp_payload
        except Exception:
            pass

        # Filtra relacionados mostrados nos cartões de blog
        if structured_response.get("blog_posts"):
            for b in structured_response["blog_posts"]:
                rel = b.get("related_products") or []
                b["related_products"] = [p for p in rel if p.get("id") not in shown_ids]

        # Atualiza memória de IDs exibidos
        new_ids = [p.get("id") for p in (structured_response.get("products") or []) if isinstance(p, dict) and p.get("id") is not None]
        try:
            for b in structured_response.get("blog_posts", []) or []:
                for rp in b.get("related_products", []) or []:
                    if rp.get("id") is not None:
                        new_ids.append(rp.get("id"))
        except Exception:
            pass
        try:
            state.shown_product_ids = list(set(list(getattr(state, "shown_product_ids", []) or []) + new_ids))
        except Exception:
            pass

        # Atualiza nosso histórico de sessão
        state.chat_history.append({"role": "assistant", "content": final_text})
        session_manager.update_session(session_id, state)

        logger.info("=" * 80)
        return structured_response

    def close(self) -> None:
        """Libera recursos, como conexões de banco de dados na instância de ferramentas."""
        self.product_tools_instance.close()

