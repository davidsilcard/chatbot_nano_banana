#!/usr/bin/env python3
import sys
import os

# Adiciona o diretório raiz do projeto ao sys.path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def check_table_content(table_name: str):
    """Verifica e reporta o conteúdo de uma tabela específica."""
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            # Conta o total de registros
            cur.execute(f"SELECT COUNT(*) FROM {table_name};")
            total_rows = cur.fetchone()[0]
            logger.info(f"Tabela '{table_name}': {total_rows} registros no total.")

            # Conta quantos registros têm embedding
            cur.execute(f"SELECT COUNT(*) FROM {table_name} WHERE embedding IS NOT NULL;")
            rows_with_embedding = cur.fetchone()[0]
            logger.info(f"Tabela '{table_name}': {rows_with_embedding} registros com embeddings.")

            if total_rows > 0 and rows_with_embedding < total_rows:
                logger.warning(
                    f"Atenção: {total_rows - rows_with_embedding} registros em '{table_name}' estão sem embedding."
                )

    except Exception as e:
        logger.error(f"Erro ao verificar a tabela '{table_name}': {e}", exc_info=True)
    finally:
        if conn:
            conn.close()


def main():
    """Função principal para testar o conteúdo do banco de dados."""
    logger.info("--- Iniciando verificação do conteúdo do banco de dados ---")
    check_table_content("products")
    check_table_content("blog_posts")
    logger.info("--- Verificação concluída ---")


if __name__ == "__main__":
    main()
