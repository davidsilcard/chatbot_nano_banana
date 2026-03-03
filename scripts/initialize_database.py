#!/usr/bin/env python3
import sys
import os

# Adiciona o diretório raiz do projeto ao sys.path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

import psycopg

from src.utils.logger import get_logger
from src.config.settings import get_settings

logger = get_logger(__name__)

# Importa a função de conexão diretamente para evitar dependências circulares
# ou o uso de uma instância de storage que pode não ser ideal aqui.
from src.rag.db_manager import get_db_connection

settings = get_settings()
EMBEDDING_DIMENSION = int(settings.EMBEDDING_DIMENSION)


def create_tables(conn, embedding_dimension: int):
    """
    Cria as tabelas 'products', 'blog_posts' e 'document_chunks' no banco de dados se elas não existirem.

    Observação: não usamos parâmetros SQL para a dimensão do vector porque o Postgres
    exige um literal/identificador no modifier do tipo (vector(N)). Então construímos
    a string SQL com a dimensão já interpolada — a variável é um inteiro e controlada.
    """
    logger.info("Verificando e criando a extensão pgvector, se necessário...")

    # Insere a dimensão diretamente nas DDLs (seguro porque é um int vindo de ENV/const)
    d = int(embedding_dimension)
    commands = (
        # products
        f"""
        CREATE TABLE IF NOT EXISTS products (
            id SERIAL PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            category VARCHAR(255),
            url VARCHAR(2048) UNIQUE NOT NULL,
            description_text TEXT,
            technical_data JSONB,
            image_urls JSONB,
            colors JSONB,
            embedding vector({d}),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        );
        """,
        # blog_posts
        f"""
        CREATE TABLE IF NOT EXISTS blog_posts (
            id SERIAL PRIMARY KEY,
            title VARCHAR(255) NOT NULL,
            url VARCHAR(2048) UNIQUE NOT NULL,
            publication_date DATE,
            content_html TEXT,
            content_text TEXT,
            featured_image_url VARCHAR(2048),
            produtos_relacionados JSONB,
            embedding vector({d}),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        );
        """,
        # document_chunks: stores chunks of documents with embeddings
        f"""
        CREATE TABLE IF NOT EXISTS document_chunks (
            id SERIAL PRIMARY KEY,
            parent_table VARCHAR(128) NOT NULL,
            parent_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            chunk_text TEXT NOT NULL,
            metadata JSONB,
            embedding vector({d}),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (parent_table, parent_id, chunk_index)
        );
        """,
        # blog_product_relations: relações pré-computadas entre posts do blog e produtos
        f"""
        CREATE TABLE IF NOT EXISTS blog_product_relations (
            id SERIAL PRIMARY KEY,
            blog_post_id INTEGER NOT NULL REFERENCES blog_posts(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            score NUMERIC,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (blog_post_id, product_id)
        );
        """,
    )
    try:
        with conn.cursor() as cur:
            # Garantir extensão antes de criar colunas do tipo vector
            try:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            except Exception as e:
                logger.warning("Falha ao criar/verificar extensão 'vector': %s", e)

            for command in commands:
                cur.execute(command)
            conn.commit()
            logger.info(
                "Tabelas 'products', 'blog_posts' e 'document_chunks' verificadas/criadas com sucesso com dimensão de vetor %s.",
                embedding_dimension,
            )
    except psycopg.Error as e:
        logger.error("Erro ao criar as tabelas: %s", e)
        conn.rollback()


def create_indexes(conn):
    """
    Garante índices auxiliares para acelerar as consultas usadas pelo agente:
    - pg_trgm para acelerar buscas com ILIKE em textos longos.
    - Índices ivfflat parciais para buscas vetoriais por tabela pai.
    """
    logger.info("Garantindo extensões e índices para consultas de busca híbrida...")

    index_commands = (
        # Índices GIN com trigramas para acelerar ILIKE nos chunks por tabela
        "CREATE INDEX IF NOT EXISTS idx_document_chunks_chunk_text_products_trgm "
        "ON document_chunks USING gin (chunk_text gin_trgm_ops) WHERE parent_table = 'products';",
        "CREATE INDEX IF NOT EXISTS idx_document_chunks_chunk_text_blog_trgm "
        "ON document_chunks USING gin (chunk_text gin_trgm_ops) WHERE parent_table = 'blog_posts';",
        # Índice GIN para fallback lexical direto em blog_posts.content_text
        "CREATE INDEX IF NOT EXISTS idx_blog_posts_content_text_trgm "
        "ON blog_posts USING gin (content_text gin_trgm_ops);",
        # Índices vetoriais aproximados por tabela para reduzir seq scans em document_chunks
        "CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_products "
        "ON document_chunks USING ivfflat (embedding vector_l2_ops) WITH (lists = 100) "
        "WHERE parent_table = 'products';",
        "CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_blog_posts "
        "ON document_chunks USING ivfflat (embedding vector_l2_ops) WITH (lists = 100) "
        "WHERE parent_table = 'blog_posts';",
    )

    try:
        with conn.cursor() as cur:
            # Extensão necessária para os índices de trigramas
            try:
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
            except Exception as e:  # pragma: no cover - apenas log
                logger.warning("Falha ao criar/verificar extensão 'pg_trgm': %s", e)

            for command in index_commands:
                try:
                    cur.execute(command)
                except psycopg.Error as e:
                    logger.warning("Falha ao criar índice (%s): %s", command, e)
            conn.commit()

            # Atualiza estatísticas para o otimizador aproveitar os índices recém-criados
            try:
                cur.execute("ANALYZE document_chunks;")
                cur.execute("ANALYZE blog_posts;")
                conn.commit()
            except psycopg.Error as e:
                logger.warning("Falha ao executar ANALYZE após criação dos índices: %s", e)
        logger.info("Extensões e índices garantidos com sucesso.")
    except psycopg.Error as e:
        logger.error("Erro ao garantir os índices auxiliares: %s", e)
        conn.rollback()


def main():
    """Função principal para inicializar o banco de dados."""
    logger.info("Iniciando a inicialização do banco de dados...")
    # Conecta como superusuário para garantir que pode criar tabelas.
    conn = get_db_connection(is_superuser=True)
    if conn:
        create_tables(conn, EMBEDDING_DIMENSION)
        create_indexes(conn)
        conn.close()
        logger.info("\nInicialização do banco de dados concluída.")


if __name__ == "__main__":
    main()
