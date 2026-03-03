from __future__ import annotations

"""
Camada de ações para o histórico de compras fictícias por CNPJ.

Mantém a ideia de peças modulares: garantir tabela, inserir compras e consultar
as últimas compras para personalizar a abertura do atendimento.
"""

from typing import Any, Dict, List, Optional
import re

from psycopg.rows import dict_row

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


_DDL = """
CREATE TABLE IF NOT EXISTS compras (
    id SERIAL PRIMARY KEY,
    cnpj VARCHAR(20) NOT NULL,
    product_id INT NULL,
    product_name TEXT,
    quantity INT NOT NULL DEFAULT 1,
    unit_price NUMERIC(12,2) NULL,
    purchased_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_compras_cnpj ON compras(cnpj);
CREATE INDEX IF NOT EXISTS idx_compras_purchased_at ON compras(purchased_at DESC);
"""


def _normalize_cnpj(cnpj: str) -> str:
    return re.sub(r"\D", "", cnpj or "")


def ensure_compras_table(*, superuser: bool = False) -> None:
    conn = None
    try:
        conn = get_db_connection(is_superuser=superuser)
        with conn.cursor() as cur:
            cur.execute(_DDL)
        logger.info("Tabela 'compras' criada/verificada com sucesso.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao criar/verificar tabela 'compras': %s", exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def add_compra(
    *,
    cnpj: str,
    product_id: Optional[int] = None,
    product_name: Optional[str] = None,
    quantity: int = 1,
    unit_price: Optional[float] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Insere uma compra fictícia básica para o CNPJ informado."""
    normalized = _normalize_cnpj(cnpj)
    if not normalized:
        raise ValueError("CNPJ não pode ser vazio.")
    if not product_id and not product_name:
        raise ValueError("Informe ao menos 'product_id' ou 'product_name'.")

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO compras (cnpj, product_id, product_name, quantity, unit_price, notes)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING *;
                """,
                (normalized, product_id, product_name, max(1, int(quantity)), unit_price, notes),
            )
            return cur.fetchone() or {}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao registrar compra de %s: %s", normalized, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def list_compras_by_cnpj(cnpj: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Retorna as últimas compras do cliente (ordem decrescente por data)."""
    normalized = _normalize_cnpj(cnpj)
    if not normalized:
        return []
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, cnpj, product_id, product_name, quantity, unit_price,
                       purchased_at
                FROM compras
                WHERE cnpj = %s
                ORDER BY purchased_at DESC
                LIMIT %s;
                """,
                (normalized, limit),
            )
            return cur.fetchall() or []
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar compras de %s: %s", normalized, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

