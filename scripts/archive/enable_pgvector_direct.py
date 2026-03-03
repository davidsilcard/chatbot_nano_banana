#!/usr/bin/env python3
"""
scripts/enable_pgvector_direct.py

Conecta diretamente ao Postgres (usando as credenciais em src/scraping/config.py)
e executa CREATE EXTENSION IF NOT EXISTS vector; sem registrar o adaptador pgvector
antes de a extensão existir (evita o erro 'vector type not found').
"""
import sys
import psycopg2
from src.scraping import config
from src.utils.logger import get_logger

logger = get_logger(__name__)

def main():
    cfg = config.DATABASE_CONFIG
    logger.info(
        "Tentando conectar ao banco com as seguintes configurações (só host/port/db):"
    )
    logger.info(
        "  host=%s, port=%s, dbname=%s, user=%s",
        cfg.get('host'),
        cfg.get('port'),
        cfg.get('dbname'),
        cfg.get('user'),
    )
    try:
        conn = psycopg2.connect(**cfg)
    except Exception as e:
        logger.error("Erro ao conectar ao banco: %s", e)
        return 1

    try:
        with conn.cursor() as cur:
            logger.info("Executando: CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        conn.commit()
        logger.info("Extensão 'vector' habilitada com sucesso (ou já estava habilitada).")
        return 0
    except Exception as e:
        logger.error("Erro ao executar CREATE EXTENSION: %s", e)
        conn.rollback()
        return 2
    finally:
        conn.close()

if __name__ == '__main__':
    raise SystemExit(main())
