from typing import Any, Dict, List, Optional

from .db_manager import get_db_connection
from ..utils.logger import get_logger
from .retriever import Retriever
from .reranker import get_reranker

logger = get_logger(__name__)


class HybridSearch:
    """
    Combina busca vetorial (semântica) e busca por palavra-chave (lexical)
    para encontrar os resultados mais relevantes na base de conhecimento.
    """

    def __init__(self):
        # Garante que a extensão 'vector' exista usando uma conexão de superusuário
        # na inicialização. Esta conexão é de curta duração e apenas para setup.
        try:
            with get_db_connection(is_superuser=True) as conn:
                logger.info("Conexão de superusuário para setup inicial bem-sucedida.")
        except Exception as e:
            logger.error(f"Falha ao garantir a extensão 'vector' na inicialização: {e}")

        self.retriever = Retriever()
        # Reranker (opcional) com FlagEmbedding; cai em Noop se indisponível
        self.reranker = get_reranker()
        logger.info("HybridSearch inicializado com uma instância de Retriever.")
        # O embedding_service é importado dentro do método para evitar import circular

    def search(
        self,
        query: str,
        top_k: int = 5,
        alpha: float = 0.5,
        table_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executa a busca híbrida.

        Args:
            query (str): A pergunta do usuário.
            top_k (int): O número de resultados a serem retornados.
            alpha (float): O peso da busca vetorial (0.0 a 1.0).
                           1.0 = Apenas vetorial, 0.0 = Apenas palavra-chave.
            table_filter (Optional[str]): Filtra a busca para 'products' ou 'blog_posts'.

        Returns:
            Uma lista de dicionários contendo os resultados mais relevantes.
        """
        log_message = f"Executando busca híbrida para: '{query}'"
        if table_filter:
            log_message += f" (filtrando por tabela: '{table_filter}')"
        logger.info(log_message)

        # Importa o serviço de embedding aqui para evitar import circular
        from .embedding_service import generate_embedding

        # 1. Gera o embedding da query uma única vez
        query_embedding = generate_embedding(query)
        if not query_embedding:
            logger.warning(
                f"Não foi possível gerar embedding para a query: '{query}'. Prosseguindo apenas com busca por palavra-chave."
            )
            # Define resultados vetoriais como vazios e continua para a busca por palavra-chave
            vector_results_products = []
            vector_results_posts = []
        else:
            # 2. Realiza a busca vetorial
            vector_results_products = []
            if not table_filter or table_filter == "products":
                vector_results_products = self.retriever.vector_search(
                    query_embedding=query_embedding, table_name="products", limit=top_k * 2
                )

            vector_results_posts = []
            if not table_filter or table_filter == "blog_posts":
                vector_results_posts = self.retriever.vector_search(
                    query_embedding=query_embedding, table_name="blog_posts", limit=top_k * 2
                )

        # 3. Realiza a busca por palavra-chave em ambas as fontes
        keyword_results_products = []
        if not table_filter or table_filter == "products":
            keyword_results_products = self.retriever.keyword_search(query, "products", limit=top_k * 2)

        keyword_results_posts = []
        if not table_filter or table_filter == "blog_posts":
            keyword_results_posts = self.retriever.keyword_search(query, "blog_posts", limit=top_k * 2)

        # 4. Combina (RRF)
        all_vector_results = vector_results_products + vector_results_posts
        all_keyword_results = keyword_results_products + keyword_results_posts
        combined_results = self._rerank_results(all_vector_results, all_keyword_results, alpha)

        # 5. Dedup e pool de candidatos para reranqueamento
        candidate_pool = []
        seen_ids = set()
        pool_size = max(top_k * 4, 20)
        for result in combined_results:
            item_id = (result.get("table"), result.get("id"))
            if item_id in seen_ids:
                continue
            candidate_pool.append(result)
            seen_ids.add(item_id)
            if len(candidate_pool) >= pool_size:
                break

        # 6. Reranker (cross-encoder) se disponível
        reranker = getattr(self, "reranker", None)
        if reranker and getattr(reranker, "available", False):
            candidate_pool = reranker.rerank(query, candidate_pool)

        # 7. Retorna top_k
        final_results = candidate_pool[:top_k]
        logger.info(f"Busca híbrida encontrou {len(final_results)} resultados únicos.")
        return final_results

    def _rerank_results(
        self,
        vector_results: List[Dict[str, Any]],
        keyword_results: List[Dict[str, Any]],
        alpha: float,
    ) -> List[Dict[str, Any]]:
        """Combina os resultados usando a técnica Reciprocal Rank Fusion (RRF)."""
        scores: Dict[Any, Dict[str, Any]] = {}
        k = 60  # Parâmetro de suavização do RRF

        all_results = {
            "vector": (vector_results, alpha),
            "keyword": (keyword_results, 1 - alpha),
        }

        for result_type, (results, weight) in all_results.items():
            for i, doc in enumerate(results):
                doc_id = (doc.get("table"), doc.get("id"))
                if doc_id not in scores:
                    scores[doc_id] = {"score": 0, "doc": doc}
                scores[doc_id]["score"] += weight * (1 / (k + i + 1))

        sorted_docs = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
        return [item["doc"] for item in sorted_docs]

    def close(self) -> None:
        """Fecha recursos utilizados pelo HybridSearch."""
        self.retriever.close()
