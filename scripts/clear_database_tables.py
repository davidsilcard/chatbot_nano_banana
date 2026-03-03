#!/usr/bin/env python3
import sys
import os
import psycopg

# Adiciona o diretório raiz do projeto ao sys.path para importações corretas
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.utils.logger import get_logger

logger = get_logger(__name__)

from src.rag.db_manager import get_db_connection


def clear_tables(conn, lock_timeout="5s", statement_timeout="60s"):
    """
    Limpa todos os dados das tabelas 'products' e 'blog_posts'.

    Usa SAVEPOINT por tabela para que um erro em uma tabela (ex.: lock timeout)
    não aborte toda a transação e permita tentar truncar as próximas tabelas.
    """
    tables_to_clear = ["products", "blog_posts", "document_chunks"]
    try:
        # Como a conexão está em modo autocommit, cada TRUNCATE será executado
        # e comitado individualmente. A lógica de savepoint não é necessária.
        with conn.cursor() as cur:
            for table in tables_to_clear:
                logger.info("Limpando a tabela '%s'...", table)
                try:
                    cur.execute(f"TRUNCATE TABLE public.{table} RESTART IDENTITY CASCADE;")
                    logger.info("Tabela '%s' limpa com sucesso.", table)
                except psycopg.Error as e:
                    logger.error("Falha ao truncar a tabela '%s': %s", table, e)
                    # A execução irá parar aqui se uma tabela falhar, o que é um comportamento seguro.
    except psycopg.Error as e:
        logger.error("Erro ao limpar as tabelas: %s", e)


def main():
    """Função principal para executar a limpeza."""
    logger.info("Iniciando o processo de limpeza do banco de dados...")
    # Conecta como superusuário para garantir que pode truncar tabelas.
    conn = get_db_connection(is_superuser=True)
    if conn:
        # Opcional: expor timeouts via variáveis de ambiente
        lock_timeout = os.getenv("DB_LOCK_TIMEOUT", "5s")
        statement_timeout = os.getenv("DB_STATEMENT_TIMEOUT", "60s")
        clear_tables(conn, lock_timeout=lock_timeout, statement_timeout=statement_timeout)
        try:
            conn.close()
        except Exception:
            logger.exception("Falha ao fechar a conexão com o banco de dados.")
        logger.info("\nLimpeza concluída. O banco de dados está pronto para receber novos dados.")


if __name__ == "__main__":
    main()
