"""Consultas simples relacionadas à tabela de produtos."""

from __future__ import annotations

from typing import Any, Dict, List
import json
from decimal import Decimal

from psycopg.rows import dict_row

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _normalize_product_row(row: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(row, dict):
        return row
    row.setdefault("table", "products")
    price = row.get("price")
    if isinstance(price, Decimal):
        row["price"] = float(price)
    images = row.get("image_urls")
    if isinstance(images, str):
        try:
            parsed = json.loads(images)
            if isinstance(parsed, list):
                row["image_urls"] = parsed
            elif parsed:
                row["image_urls"] = [parsed]
        except json.JSONDecodeError:
            if images:
                row["image_urls"] = [images]
    elif images is None:
        row["image_urls"] = []
    elif isinstance(images, dict):
        row["image_urls"] = list(images.values())
    if row.get("image_urls") and not row.get("featured_image_url"):
        row["featured_image_url"] = row["image_urls"][0]
    if "description" not in row and row.get("description_text"):
        row["description"] = row["description_text"]
    if row.get("url") and not row.get("product_url"):
        row["product_url"] = row["url"]
    return row


def list_categories(limit: int = 30) -> List[str]:
    """Retorna categorias distintas disponíveis na tabela de produtos."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT TRIM(category)
                FROM products
                WHERE category IS NOT NULL AND TRIM(category) <> ''
                ORDER BY TRIM(category)
                LIMIT %s;
                """,
                (limit,),
            )
            rows = cur.fetchall() or []
        categories = [row[0] for row in rows if isinstance(row[0], str) and row[0].strip()]
        return categories
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar categorias: %s", exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def list_products_by_category(category: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Busca produtos que pertencem à categoria informada."""
    category = (category or "").strip()
    if not category:
        return []

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id,
                       name,
                       category,
                       description_text,
                       image_urls,
                       url,
                       technical_data,
                       colors
                FROM products
                WHERE category = %s
                ORDER BY id DESC
                LIMIT %s;
                """,
                (category, limit),
            )
            rows = cur.fetchall() or []
        return [_normalize_product_row(row) for row in rows]
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar produtos da categoria '%s': %s", category, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def get_product_by_id(product_id: int) -> Dict[str, Any] | None:
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id,
                       name,
                       category,
                       description_text,
                       image_urls,
                       url,
                       technical_data,
                       colors
                FROM products
                WHERE id = %s;
                """,
                (product_id,),
            )
            row = cur.fetchone()
        return _normalize_product_row(row) if row else None
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao buscar produto %s: %s", product_id, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
