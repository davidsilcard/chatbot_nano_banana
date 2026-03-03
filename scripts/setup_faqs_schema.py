#!/usr/bin/env python3
import os
import sys
from typing import Optional

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


DDL = r"""
CREATE TABLE IF NOT EXISTS faqs (
  id SERIAL PRIMARY KEY,
  question TEXT NOT NULL,
  answer_text TEXT NOT NULL,
  tags TEXT[] NULL,
  related_product_ids JSONB DEFAULT '[]'::jsonb,
  url_slug TEXT UNIQUE,
  source_url TEXT NULL,
  status TEXT NOT NULL DEFAULT 'published',
  last_updated TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Índices úteis
CREATE INDEX IF NOT EXISTS idx_faqs_status ON faqs(status);
CREATE INDEX IF NOT EXISTS idx_faqs_last_updated ON faqs(last_updated);
CREATE INDEX IF NOT EXISTS idx_faqs_tags ON faqs USING GIN(tags);
"""


def ensure_schema() -> None:
    conn = None
    try:
        conn = get_db_connection(is_superuser=True)
        with conn.cursor() as cur:
            cur.execute(DDL)
        logger.info("Tabela 'faqs' criada/verificada com sucesso.")
    except Exception as e:
        logger.exception("Falha ao criar/verificar tabela 'faqs': %s", e)
        raise
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def main() -> None:
    ensure_schema()


if __name__ == "__main__":
    main()
