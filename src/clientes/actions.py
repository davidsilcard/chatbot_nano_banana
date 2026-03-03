"""
Ações relacionadas ao módulo de clientes fictícios.

Esta camada segue a ideia de “peças de lego”: cada função executa uma ação
específica (criar tabela, consultar, inserir/atualizar), permitindo encaixar o
fluxo em diferentes pontos do agente vendedor.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
import re

from psycopg.rows import dict_row
from psycopg.types.json import Json

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)

# DDL responsável por garantir a tabela e artefatos auxiliares.
_DDL = """
CREATE TABLE IF NOT EXISTS clientes (
    id SERIAL PRIMARY KEY,
    cnpj VARCHAR(20) UNIQUE NOT NULL,
    razao_social TEXT,
    nome_fantasia TEXT,
    segmento TEXT,
    porte TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    preferencias JSONB NOT NULL DEFAULT '{}'::jsonb,
    observacoes TEXT,
    contato_nome TEXT,
    contato_telefone TEXT,
    contato_ramal TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION trg_clientes_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_clientes_updated_at ON clientes;

CREATE TRIGGER trg_clientes_updated_at
BEFORE UPDATE ON clientes
FOR EACH ROW
EXECUTE FUNCTION trg_clientes_set_updated_at();

CREATE INDEX IF NOT EXISTS idx_clientes_cnpj ON clientes (cnpj);
CREATE INDEX IF NOT EXISTS idx_clientes_segmento ON clientes (segmento);

ALTER TABLE clientes
    ADD COLUMN IF NOT EXISTS contato_nome TEXT,
    ADD COLUMN IF NOT EXISTS contato_telefone TEXT,
    ADD COLUMN IF NOT EXISTS contato_ramal TEXT;
"""


def _normalize_cnpj(cnpj: str) -> str:
    """Remove caracteres não numéricos do CNPJ e retorna apenas os dígitos."""
    digits = re.sub(r"\D", "", cnpj or "")
    return digits


def ensure_clientes_table(*, superuser: bool = False) -> None:
    """
    Garante a existência da tabela `clientes` com colunas pensadas para o fluxo
    de atendimento (identificação, preferências e audit trail simples).
    """
    conn = None
    try:
        conn = get_db_connection(is_superuser=superuser)
        with conn.cursor() as cur:
            cur.execute(_DDL)
        logger.info("Tabela 'clientes' criada/verificada com sucesso.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao criar/verificar tabela 'clientes': %s", exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def upsert_cliente(
    *,
    cnpj: str,
    razao_social: Optional[str] = None,
    nome_fantasia: Optional[str] = None,
    segmento: Optional[str] = None,
    porte: Optional[str] = None,
    preferencias: Optional[Dict[str, Any]] = None,
    observacoes: Optional[str] = None,
    contato_nome: Optional[str] = None,
    contato_telefone: Optional[str] = None,
    contato_ramal: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Insere ou atualiza um cliente fictício.

    Retorna sempre o registro normalizado após a operação.
    """
    payload = preferencias or {}
    normalized_cnpj = _normalize_cnpj(cnpj)
    if not normalized_cnpj:
        raise ValueError("CNPJ não pode ser vazio.")
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO clientes (
                    cnpj,
                    razao_social,
                    nome_fantasia,
                    segmento,
                    porte,
                    preferencias,
                    observacoes,
                    contato_nome,
                    contato_telefone,
                    contato_ramal
                )
                VALUES (%(cnpj)s, %(razao_social)s, %(nome_fantasia)s, %(segmento)s,
                        %(porte)s, %(preferencias)s, %(observacoes)s,
                        %(contato_nome)s, %(contato_telefone)s, %(contato_ramal)s)
                ON CONFLICT (cnpj) DO UPDATE SET
                    razao_social = EXCLUDED.razao_social,
                    nome_fantasia = EXCLUDED.nome_fantasia,
                    segmento = EXCLUDED.segmento,
                    porte = EXCLUDED.porte,
                    preferencias = EXCLUDED.preferencias,
                    observacoes = EXCLUDED.observacoes,
                    contato_nome = EXCLUDED.contato_nome,
                    contato_telefone = EXCLUDED.contato_telefone,
                    contato_ramal = EXCLUDED.contato_ramal,
                    updated_at = NOW()
                RETURNING *;
                """,
                {
                    "cnpj": normalized_cnpj,
                    "razao_social": razao_social,
                    "nome_fantasia": nome_fantasia,
                    "segmento": segmento,
                    "porte": porte,
                    "preferencias": Json(payload),
                    "observacoes": observacoes,
                    "contato_nome": contato_nome,
                    "contato_telefone": contato_telefone,
                    "contato_ramal": contato_ramal,
                },
            )
            saved = cur.fetchone()
        logger.info("Cliente %s inserido/atualizado.", normalized_cnpj)
        return saved or {}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao inserir/atualizar cliente %s: %s", normalized_cnpj, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def get_cliente_by_cnpj(cnpj: str) -> Optional[Dict[str, Any]]:
    """Recupera um cliente pelo CNPJ, retornando None quando não existir."""
    normalized_cnpj = _normalize_cnpj(cnpj)
    if not normalized_cnpj:
        return None
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM clientes WHERE cnpj = %s;", (normalized_cnpj,))
            return cur.fetchone()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao buscar cliente %s: %s", normalized_cnpj, exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def list_clientes(limit: int = 50) -> List[Dict[str, Any]]:
    """Lista clientes fictícios para debug/testes rápidos."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT * FROM clientes ORDER BY updated_at DESC LIMIT %s;",
                (limit,),
            )
            return cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        logger.exception("Falha ao listar clientes: %s", exc)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
