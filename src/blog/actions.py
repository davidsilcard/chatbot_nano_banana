"""Consultas relacionadas a posts do blog."""

from __future__ import annotations

from typing import Any, Dict, List

from psycopg.rows import dict_row

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def list_blog_posts_for_product(product_id: int, limit: int = 3) -> List[Dict[str, Any]]:
    """Retorna posts do blog relacionados a um produto específico."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT bp.id,
                       bp.title,
                       bp.featured_image_url,
                       bp.content_text,
                       bp.url,
                       r.score
                FROM blog_product_relations r
                JOIN blog_posts bp ON bp.id = r.blog_post_id
                WHERE r.product_id = %s
                ORDER BY r.score DESC NULLS LAST, bp.id DESC
                LIMIT %s;
                """,
                (product_id, limit),
            )
            rows = cur.fetchall() or []
        normalized: List[Dict[str, Any]] = []
        for row in rows:
            summary = row.get("content_text") or ""
            if summary and len(summary) > 320:
                summary = summary[:317] + "..."
            normalized.append(
                {
                    "table": "blog_posts",
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "summary": summary,
                    "featured_image_url": row.get("featured_image_url"),
                    "url": row.get("url"),
                }
            )
        return normalized
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar posts do blog para o produto %s: %s", product_id, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
