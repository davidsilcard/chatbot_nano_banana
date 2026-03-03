#!/usr/bin/env python3
"""
scripts/enable_pgvector.py

Script utilitário para habilitar a extensão pgvector no banco de dados
configurado em src/scraping/config.py. Usa a função get_db_connection()
já presente no projeto para garantir que as mesmas credenciais/host sejam usadas.
"""

from src.scraping import storage
from src.utils.logger import get_logger

logger = get_logger(__name__)

def main():
    conn = storage.get_db_connection()
    if not conn:
        logger.error(
            "Não foi possível conectar ao banco de dados. Verifique as variáveis de ambiente em .env."
        )
        return 1

    try:
        with conn.cursor() as cur:
            logger.info("Habilitando extensão 'vector' (pgvector) no banco de dados...")
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        conn.commit()
        logger.info("Extensão 'vector' habilitada com sucesso (ou já estava habilitada).")
        return 0
    except Exception as e:
        logger.error("Erro ao habilitar a extensão 'vector': %s", e)
        conn.rollback()
        return 2
    finally:
        conn.close()

if __name__ == "__main__":
    raise SystemExit(main())
