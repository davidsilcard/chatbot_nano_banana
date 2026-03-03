#!/usr/bin/env python3
"""
Gera relações pré-computadas entre posts do blog e produtos.

Para cada post com `content_text`, executa uma busca HybridSearch contra `products`
e salva os top-K com score em `blog_product_relations`.
"""
import os
import sys
from typing import List, Dict

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.utils.logger import get_logger
from src.rag.db_manager import get_db_connection
from src.rag.hybrid_search import HybridSearch

logger = get_logger(__name__)


def fetch_blog_posts(limit: int | None = None) -> List[Dict]:
    rows: List[Dict] = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            sql = "SELECT id, title, content_text FROM blog_posts WHERE content_text IS NOT NULL AND content_text <> '' ORDER BY id"
            if limit:
                sql += " LIMIT %s"
                cur.execute(sql, (limit,))
            else:
                cur.execute(sql)
            for rid, title, content_text in cur.fetchall():
                rows.append({"id": rid, "title": title, "content_text": content_text})
    return rows


def upsert_relations(blog_post_id: int, products: List[Dict]) -> int:
    """Insere/atualiza relacionamentos para um post."""
    count = 0
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            for item in products:
                pid = int(item.get("id"))
                score = float(item.get("score", 0.0)) if item.get("score") is not None else None
                cur.execute(
                    """
                    INSERT INTO blog_product_relations (blog_post_id, product_id, score)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (blog_post_id, product_id)
                    DO UPDATE SET score = EXCLUDED.score, created_at = CURRENT_TIMESTAMP;
                    """,
                    (blog_post_id, pid, score),
                )
                count += 1
    return count


def main(top_k: int = 4, alpha: float = 0.5, limit_posts: int | None = None) -> None:
    logger.info("Iniciando geração de relações blog→produtos (top_k=%s, alpha=%s)", top_k, alpha)
    hs = HybridSearch()
    posts = fetch_blog_posts(limit_posts)
    logger.info("%s posts encontrados para processar.", len(posts))
    total_pairs = 0
    for post in posts:
        q = (post.get("content_text") or post.get("title") or "").strip()
        if not q:
            continue
        results = hs.search(query=q, top_k=top_k, alpha=alpha, table_filter="products")
        # results são itens com 'id', 'table', e score implícito pelo reranker; não temos score direto,
        # mas podemos adicionar um pseudo-score ordenado.
        for idx, r in enumerate(results):
            # adiciona 'score' aproximado baseado na ordem RRF/reranker
            r["score"] = 1.0 - (idx / max(1, len(results)))
        inserted = upsert_relations(post["id"], results)
        total_pairs += inserted
        logger.info("Post %s → %s relações salvas.", post["id"], inserted)
    logger.info("Relações geradas. Total de pares inseridos/atualizados: %s", total_pairs)


if __name__ == "__main__":
    # parâmetros simples via env
    top_k = int(os.getenv("RELATED_PRODUCTS_TOP_K", "4"))
    alpha = float(os.getenv("RELATED_PRODUCTS_ALPHA", "0.5"))
    limit_posts_env = os.getenv("RELATIONS_LIMIT_POSTS")
    limit_posts = int(limit_posts_env) if limit_posts_env else None
    main(top_k=top_k, alpha=alpha, limit_posts=limit_posts)

