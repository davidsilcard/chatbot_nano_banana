from typing import Any, Dict, List, Optional

from pydantic import ValidationError
from ..vision.image_utils import image_to_base64_string
from ..rag.hybrid_search import HybridSearch
from ..rag.retriever import Retriever
from ..vision.image_processor import ImageProcessor
from .schemas import ProductSchema
from .tool_gateway import ToolGateway, ToolGatewayConfig
from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)


class ProductTools:
    """
    A collection of tools related to product search and management that
    o agente vendedor pode usar.
    """

    def __init__(self):
        """Initializes the tools, setting up necessary components like the search retriever."""
        logger.info("Initializing ProductTools...")
        self.image_processor = ImageProcessor()
        self.hybrid_search = HybridSearch()
        self.retriever = Retriever()  # Usaremos para buscas diretas por ID
        settings = get_settings()
        self.tool_gateway = ToolGateway(
            config=ToolGatewayConfig(
                mode=settings.TOOL_CONNECTOR_MODE,
                mcp_proxy_url=settings.MCP_PROXY_URL,
                timeout_seconds=settings.MCP_REQUEST_TIMEOUT_SECONDS,
                auth_token=settings.MCP_PROXY_AUTH_TOKEN,
            ),
            local_handlers={
                "search_products_only": self._search_products_only_local,
                "search_faqs_only": self._search_faqs_only_local,
                "search_blog_posts_only": self._search_blog_posts_only_local,
            },
        )
        logger.info("HybridSearch component initialized for ProductTools.")

    def _validate_and_normalize_results(self, raw_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Valida e normaliza uma lista de resultados brutos da busca para o formato ProductSchema.
        """
        try:
            logger.info(f"Normalizing {len(raw_results)} raw results.")

            validated_results = []
            for item in raw_results:
                try:
                    # Extrai metadados e unifica campos para o ProductSchema
                    # Ponto 2: Passamos todos os metadados para o schema, garantindo manutenibilidade.
                    metadata = item.get("metadata", {}) or {}
                    item_data = metadata.copy()  # Começamos com todos os campos dos metadados

                    # Normaliza os campos principais que o schema espera
                    item_data["id"] = item.get("id")  # O ID já é o parent_id após o enriquecimento
                    item_data["name"] = metadata.get("title")
                    item_data["description"] = item.get("description")  # 'description' é o 'chunk_text'
                    item_data["table"] = item.get("table")
                    # Preserva a URL do produto/artigo para o frontend
                    if metadata.get("url"):
                        item_data["url"] = metadata.get("url")

                    # Ponto 3: Lógica explícita e correta para popular as URLs das imagens.
                    # Se for um produto, pegue 'image_urls' dos metadados.
                    # Se for um post de blog, pegue 'featured_image_url'.
                    if item_data["table"] == "products":
                        item_data["image_urls"] = metadata.get("image_urls", [])
                        if item_data["image_urls"]:
                            logger.info(f"Normalizando produto ID {item_data['id']}: Encontradas {len(item_data['image_urls'])} imagens.")

                    elif item_data["table"] == "blog_posts":
                        item_data["image_urls"] = (  # yapf: disable
                            [metadata.get("featured_image_url")] if metadata.get("featured_image_url") else []
                        )
                    else:
                        item_data["image_urls"] = []

                    # Lógica de fallback para o nome, caso não esteja nos metadados
                    if not item_data["name"]:
                        # Pega as primeiras 5 palavras da descrição como um nome provisório
                        desc_words = (item_data.get("description", "") or "").split()
                        item_data["name"] = " ".join(desc_words[:5]) + "..."

                    # Valida com Pydantic e converte para dicionário
                    validated_product = ProductSchema(**item_data)
                    validated_results.append(validated_product.model_dump(exclude_none=True))
                except ValidationError as e:
                    logger.error(f"Item de busca inválido foi descartado. ID: {item.get('id')}. Erro: {e}")
            return validated_results
        except Exception as e:
            logger.error(f"An error occurred during result normalization: {e}")
            return [{"error": "Failed to retrieve products."}]

    def _normalize_faq_results(self, raw_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Normaliza resultados de FAQs para um formato simples, apropriado para o formatador.
        Campos: id, table='faqs', question, answer_text (curta), url.
        """
        out: List[Dict[str, Any]] = []
        for item in raw_results or []:
            try:
                if item.get("table") != "faqs":
                    # tolerante: aceita itens já mapeados como 'faqs'
                    pass
                meta = item.get("metadata", {}) or {}
                q = meta.get("title") or meta.get("question") or ""
                ans = item.get("description") or meta.get("answer_text") or ""
                url = meta.get("url") or ""
                out.append({
                    "id": item.get("id"),
                    "table": "faqs",
                    "question": q,
                    "answer_text": ans,
                    "url": url,
                })
            except Exception:
                continue
        return out

    def _coerce_tool_list_output(self, output: Any) -> List[Dict[str, Any]]:
        """
        Normaliza resposta do conector (local/MCP) para lista de dicts.
        Aceita:
        - list[dict]
        - dict com chave `results` ou `data` contendo list[dict]
        """
        if isinstance(output, list):
            return output
        if isinstance(output, dict):
            for key in ("results", "data"):
                value = output.get(key)
                if isinstance(value, list):
                    return value
        return [{"error": "Resposta inválida do conector de ferramentas."}]

    def search_products_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE no catálogo de PRODUTOS.
        Ideal para quando o usuário pede por um tipo de aviamento, renda, elástico, etc.
        A consulta (query) deve ser uma string de busca otimizada.
        Exemplo: 'renda de algodão para vestido'.
        """
        logger.info(f"Tool 'search_products_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_products_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_products_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve products."}]

    def _search_products_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em produtos."""
        try:
            raw_results = self.hybrid_search.search(query=query, top_k=16, table_filter="products")
            return self._validate_and_normalize_results(raw_results)
        except Exception as e:
            logger.error(f"An error in '_search_products_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve products."}]

    def search_faqs_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE em FAQs canônicas.
        Ideal para perguntas informativas diretas (qualidade, composição, aplicação, manutenção) e políticas.
        Retorna pares pergunta/resposta curtos para basear a `explanation`.
        """
        logger.info(f"Tool 'search_faqs_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_faqs_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_faqs_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve FAQs."}]

    def _search_faqs_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em FAQs."""
        try:
            # Busca direta no retriever para a tabela 'faqs' (sem depender do HybridSearch)
            # 1) Vetorial
            try:
                from src.rag.embedding_service import generate_embedding  # import tardio evita ciclos
                emb = generate_embedding(query)
            except Exception:
                emb = None
            vector_results: List[Dict[str, Any]] = []
            if emb:
                vector_results = self.retriever.vector_search(query_embedding=emb, table_name="faqs", limit=4)

            # 2) Lexical
            keyword_results = self.retriever.keyword_search(query=query, table_name="faqs", limit=6)

            # 3) Fusão simples: prioriza vetorial e deduplica por (table,id)
            combined: List[Dict[str, Any]] = []
            seen = set()
            for row in vector_results + keyword_results:
                key = (row.get("table"), row.get("id"))
                if key in seen:
                    continue
                combined.append(row)
                seen.add(key)
                if len(combined) >= 4:
                    break

            return self._normalize_faq_results(combined)
        except Exception as e:
            logger.error(f"An error in '_search_faqs_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve FAQs."}]

    def search_blog_posts_only(self, query: str) -> List[Dict[str, Any]]:
        """
        Use esta ferramenta para pesquisar EXCLUSIVAMENTE em artigos de BLOG.
        Ideal para quando o usuário faz perguntas sobre tendências, dicas de costura,
        inspirações ou como usar um determinado material.
        A consulta (query) deve ser uma string de busca otimizada.
        Exemplo: 'dicas para lingerie de noiva'.
        """
        logger.info(f"Tool 'search_blog_posts_only' called with query: '{query}'")
        try:
            out = self.tool_gateway.call("search_blog_posts_only", query=query)
            return self._coerce_tool_list_output(out)
        except Exception as e:
            logger.error(f"An error in 'search_blog_posts_only': {e}", exc_info=True)
            return [{"error": "Failed to retrieve blog posts."}]

    def _search_blog_posts_only_local(self, query: str) -> List[Dict[str, Any]]:
        """Implementação local da busca exclusiva em blog posts."""
        try:
            raw_results = self.hybrid_search.search(query=query, top_k=2, table_filter="blog_posts")
            return self._validate_and_normalize_results(raw_results)
        except Exception as e:
            logger.error(f"An error in '_search_blog_posts_only_local': {e}", exc_info=True)
            return [{"error": "Failed to retrieve blog posts."}]

    def get_product_details(self, product_id: int) -> Dict[str, Any]:
        """
        Use esta ferramenta para obter detalhes específicos de um produto, como cores disponíveis,
        usando o ID do produto. Você deve usar esta ferramenta se o usuário perguntar sobre
        detalhes de um produto que já foi mencionado ou selecionado.
        Exemplo de product_id: 123.

        Args:
            product_id: The unique identifier of the product.
        """
        logger.info(f"Tool 'get_product_details' called with product_id: {product_id}")
        try:
            # A busca por palavra-chave com o ID exato é uma forma eficiente de obter o item
            results = self.retriever.keyword_search(query=str(product_id), table_name="products", limit=1)
            if results:
                return results[0]
            return {"error": f"Produto com ID {product_id} não encontrado."}
        except Exception as e:
            logger.error(f"An error occurred in 'get_product_details' tool: {e}")
            return {"error": "Falha ao buscar detalhes do produto."}

    def select_product(self, product_id: int | None = None, product_name: str | None = None) -> Dict[str, Any]:
        """
        Use esta ferramenta quando o usuário indicar explicitamente que selecionou, escolheu ou
        gostou de um produto específico. Isso armazena o produto no estado da conversa para
        ações futuras, como gerar uma prévia visual.

        A assinatura agora aceita product_id e product_name como opcionais para ser tolerante a
        seleções inferidas (quando o frontend envia apenas o nome) ou quando o LLM passar
        somente um dos parâmetros.

        Args:
            product_id: (Optional) The unique identifier of the selected product.
            product_name: (Optional) The name of the selected product.
        """
        logger.info(f"Tool 'select_product' called for product ID: {product_id}, Name: {product_name}")

        # Se tivermos apenas o ID, busque detalhes para obter o nome
        resolved_name = product_name
        if product_id is not None and not product_name:
            try:
                details = self.get_product_details(product_id)
                if isinstance(details, dict) and not details.get("error"):
                    resolved_name = details.get("name") or details.get("title") or resolved_name
            except Exception as e:
                logger.warning(f"Falha ao obter detalhes para product_id={product_id}: {e}")

        # Se não houver nem ID nem nome, retorne erro amigável
        if product_id is None and not resolved_name:
            return {"status": "error", "message": "Nenhum identificador nem nome do produto fornecido."}

        # Resposta de sucesso (o agente/orquestrador é responsável por atualizar o estado da sessão)
        return {
            "status": "success",
            "message": f"Produto '{resolved_name or product_name}' (ID: {product_id}) foi registrado como selecionado.",
        }

    def generate_product_preview(
        self,
        product_id: int,
        color: str,
        image_index: int | None = None,
        color_hex: Optional[str] = None,
        edit_instruction: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Use esta ferramenta quando o usuário pedir para 'ver como fica', 'gerar uma amostra',
        'aplicar a cor' ou qualquer instrução visual para um produto que JÁ ESTÁ SELECIONADO no contexto.
        Você deve especificar a cor desejada pelo usuário.

        Args:
            product_id: O ID do produto a ser visualizado.
            color: O nome da cor solicitada (ex: 'vermelho', 'branco', 'azul marinho').
        """
        logger.info(f"Tool 'generate_product_preview' called for product {product_id} in color '{color}'.")
        # Aqui, chamaríamos a lógica real de geração de imagem.
        # Por enquanto, vamos simular a geração retornando os dados para o modelo formatar.
        product_details = self.get_product_details(product_id)
        if not product_details or "error" in product_details:
            return {"error": f"Produto com ID {product_id} não encontrado."}

        # --- LÓGICA DE GERAÇÃO DE IMAGEM ATIVADA ---
        # Precisamos de uma imagem base para editar. Usaremos a primeira imagem do produto.
        image_urls = product_details.get("image_urls")
        if not image_urls or not isinstance(image_urls, list) or not image_urls[0]:
            return {"error": "Produto não possui uma imagem de referência para a edição."}

        # Seleciona imagem específica quando fornecida
        try:
            if image_index is not None and 0 <= int(image_index) < len(image_urls):
                base_image_url = image_urls[int(image_index)]
            else:
                base_image_url = image_urls[0]
        except Exception:
            base_image_url = image_urls[0]

        # Observação: moderação de imagens foi movida para o pipeline offline.

        # Descrição do produto para o prompt de edição
        product_description = product_details.get("description_text", product_details.get("name"))

        # Normaliza hex fornecido (pode vir sem '#')
        def _normalize_hex(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            raw = str(value).strip().lstrip("#")
            if len(raw) != 6:
                return None
            try:
                int(raw, 16)
            except ValueError:
                return None
            return f"#{raw.upper()}"

        normalized_hex = _normalize_hex(color_hex)
        if not normalized_hex:
            try:
                colors = product_details.get("colors")
                if isinstance(colors, list):
                    target = str(color or "").strip().lower()
                    for entry in colors:
                        if not isinstance(entry, dict):
                            continue
                        name = str(entry.get("name") or "").strip().lower()
                        if name == target:
                            normalized_hex = _normalize_hex(entry.get("hex"))
                            if normalized_hex:
                                break
            except Exception:
                normalized_hex = None

        # Log amigável para diagnósticos de fidelidade de cor
        try:
            logger.info(
                "[PREVIEW] product_id=%s color='%s' normalized_hex=%s image_index=%s",
                product_id,
                color,
                normalized_hex,
                image_index,
            )
        except Exception:
            pass

        # Instrução de edição (usa o texto customizado quando disponível)
        color_clause = f" (hex {normalized_hex})" if normalized_hex else ""
        instruction_text = edit_instruction or (
            f"Aplique a cor '{color}'{color_clause} SOMENTE no material do produto, preservando textura, brilho, sombras e costuras. "
            "Não altere o fundo nem a forma do item. Faça uma substituição de cor realista mantendo detalhes."
        )

        try:
            # Chamada real ao ImageProcessor
            generated_image = self.image_processor.generate_preview(
                base_image_url=base_image_url,
                edit_instruction=instruction_text,
                product_description=product_description,
                color_hex=normalized_hex,
                color_name=color,
            )
            # Convertemos a imagem gerada para base64 para embutir no HTML
            base64_image = image_to_base64_string(generated_image)
        except Exception as e:
            logger.error(f"Erro ao gerar a prévia da imagem: {e}")
            return {"error": "Ocorreu um erro ao tentar gerar a prévia visual."}

        # We return the base64 string in a special key that the orchestrator will handle.
        # The main 'result' for the LLM is just a confirmation.
        return {
            "status": "success",
            "message": f"Prévia para a cor {color} gerada.",
            "_generated_image_base64": base64_image,  # Special key for the orchestrator
        }

    def close(self) -> None:
        """
        Fecha recursos utilizados pelas ferramentas, delegando para componentes que
        implementam `close()` (HybridSearch, Retriever, ImageProcessor).
        Isso evita warnings de lint/IDE e garante liberação de conexões.
        """
        # Fecha HybridSearch se disponível
        try:
            if hasattr(self, "hybrid_search") and getattr(self.hybrid_search, "close", None):
                self.hybrid_search.close()
        except Exception:
            pass

        # Fecha Retriever se disponível
        try:
            if hasattr(self, "retriever") and getattr(self.retriever, "close", None):
                self.retriever.close()
        except Exception:
            pass

        # Fecha ImageProcessor se disponível
        try:
            if hasattr(self, "image_processor") and getattr(self.image_processor, "close", None):
                self.image_processor.close()
        except Exception:
            pass
