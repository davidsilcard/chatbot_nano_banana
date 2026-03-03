from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.utils.logger import get_logger

logger = get_logger(__name__)


class NoopReranker:
    available = False

    def rerank(self, query: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return items


def _build_doc_text(item: Dict[str, Any]) -> str:
    meta = item.get("metadata") or {}
    title = meta.get("name") or meta.get("title") or ""
    desc = meta.get("description_text") or meta.get("content_text") or item.get("description") or ""
    return f"{title}\n\n{desc}".strip()


def get_reranker(model_name: str = "BAAI/bge-reranker-base"):
    """
    Tenta inicializar o reranker (FlagEmbedding). Se não disponível, retorna Noop.
    """
    try:
        from FlagEmbedding import FlagReranker  # type: ignore

        class _RerankerWrapper:
            available = True

            def __init__(self) -> None:
                try:
                    # usa fp16 quando possível para performance
                    self.model = FlagReranker(model_name, use_fp16=True)
                    logger.info("Reranker inicializado com o modelo %s", model_name)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Falha ao carregar o modelo de reranker: %s. Usando Noop.", e)
                    self.model = None
                    self.available = False

            def rerank(self, query: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
                if not self.model:
                    return items
                pairs = [(query, _build_doc_text(it)) for it in items]
                try:
                    scores = self.model.compute_score(pairs, normalize=True)
                    scored = [
                        {**items[i], "rerank_score": float(scores[i])} for i in range(len(items))
                    ]
                    scored.sort(key=lambda x: x.get("rerank_score", 0.0), reverse=True)
                    return scored
                except Exception as e:  # noqa: BLE001
                    logger.warning("Falha ao reranquear: %s. Mantendo ordem original.", e)
                    return items

        return _RerankerWrapper()
    except Exception:
        logger.info("FlagEmbedding não disponível. Reranker desativado.")
        return NoopReranker()

