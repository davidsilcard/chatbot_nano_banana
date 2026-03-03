#!/usr/bin/env python3
import sys
import os
import json
from tqdm import tqdm
from langchain_text_splitters import RecursiveCharacterTextSplitter

# Adiciona o diretório raiz do projeto ao sys.path para importações corretas
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.embedding_service import generate_embedding
from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def chunk_text(text: str, max_tokens: int = 300, overlap_tokens: int = 60):
    """
    Chunking por tokens usando RecursiveCharacterTextSplitter (tiktoken).
    Retorna uma lista de (chunk_index, chunk_text).
    """
    if not text:
        return []
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=max_tokens, chunk_overlap=overlap_tokens
    )
    pieces = [c.strip() for c in splitter.split_text(text) if c and c.strip()]
    return list(enumerate(pieces))


def build_select_query(cur, table_name: str, text_column: str, id_column: str = "id"):
    """
    Verifica colunas existentes na tabela e constrói uma query segura que
    seleciona id, texto, url e um título (se houver 'title' ou 'name').
    """
    try:
        cur.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = %s;",
            (table_name,),
        )
        existing_cols = {r[0] for r in cur.fetchall()}
    except Exception as e:
        logger.warning("Não foi possível consultar information_schema para %s: %s", table_name, e)
        existing_cols = set()

    # Título: prioriza campos comuns e cobre faqs.question
    if "title" in existing_cols:
        title_expr = "COALESCE(title, '') AS title"
    elif "name" in existing_cols:
        title_expr = "COALESCE(name, '') AS title"
    elif "question" in existing_cols:
        title_expr = "COALESCE(question, '') AS title"
    else:
        title_expr = "'' AS title"

    if "image_urls" in existing_cols:
        image_expr = "image_urls->>0 AS image_url"  # Pega o primeiro item do JSON array
    elif "featured_image_url" in existing_cols:
        image_expr = "featured_image_url AS image_url"
    else:
        image_expr = "'' AS image_url"

    # URL: usa url quando existir; fallback para url_slug em faqs
    if "url" in existing_cols:
        url_expr = "COALESCE(url, '') as url"
    elif "url_slug" in existing_cols:
        url_expr = "COALESCE(url_slug, '') as url"
    else:
        url_expr = "'' as url"

    # Evita injeção porque table/column names vêm de código controlado
    query = f"""
        SELECT {id_column} as id, {text_column} as text_content,
               {url_expr},
               {title_expr}, {image_expr}
        FROM {table_name}
        WHERE {text_column} IS NOT NULL AND {text_column} <> ''
        ORDER BY {id_column};
    """
    return query


def process_table(table_name: str, text_column: str, id_column: str = "id"):
    """
    Para cada registro da tabela especificada:
      - Divide o texto em chunks
      - Gera embeddings para cada chunk (se ainda não existir)
      - Armazena os chunks em document_chunks(parent_table, parent_id, chunk_index, chunk_text, metadata, embedding)
    """
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            logger.error("Não foi possível obter conexão com o banco.")
            return

        with conn.cursor() as cur:
            query = build_select_query(cur, table_name, text_column, id_column)

        # Executa a query fora do mesmo cursor usado para descobrir colunas
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()

        if not rows:
            logger.info("Nenhum registro novo para processar em '%s'.", table_name)
            return

        logger.info("Encontrados %s registros para gerar embeddings/chunks em '%s'.", len(rows), table_name)

        inserted_total = 0
        failed_embeddings = 0

        for row in tqdm(rows, desc=f"Processando {table_name}"):
            record_id = row[0]
            text_content = row[1] or ""
            url = row[2] or ""
            title = row[3] or ""
            image_url = row[4] or ""

            if not text_content:
                continue

            # Usa chunking por tokens (valores padrão configurados na função)
            chunks = chunk_text(text_content)
            for chunk_index, chunk in chunks:
                try:
                    with conn.cursor() as check_cur:
                        check_cur.execute(
                            "SELECT 1 FROM document_chunks WHERE parent_table = %s AND parent_id = %s AND chunk_index = %s;",
                            (table_name, record_id, chunk_index),
                        )
                        if check_cur.fetchone():
                            continue

                    embedding = generate_embedding(chunk)
                    if not embedding:
                        failed_embeddings += 1
                        logger.debug(
                            "generate_embedding returned falsy for %s id=%s chunk=%s",
                            table_name,
                            record_id,
                            chunk_index,
                        )
                        continue

                    # basic validation of embedding type/shape
                    if not isinstance(embedding, (list, tuple)):
                        logger.warning(
                            "Embedding retornado tem tipo inesperado (%s) para %s id=%s chunk=%s",
                            type(embedding),
                            table_name,
                            record_id,
                            chunk_index,
                        )
                        failed_embeddings += 1
                        continue

                    metadata = {"title": title, "url": url, "image_url": image_url, "source_table": table_name}

                    with conn.cursor() as insert_cur:
                        insert_cur.execute(
                            """
                            INSERT INTO document_chunks (parent_table, parent_id, chunk_index, chunk_text, metadata, embedding)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (parent_table, parent_id, chunk_index) DO NOTHING;
                            """,
                            (table_name, record_id, chunk_index, chunk, json.dumps(metadata), embedding),
                        )
                        # detect if insert happened by checking rowcount when supported
                        try:
                            if insert_cur.rowcount and insert_cur.rowcount > 0:
                                inserted_total += 1
                        except Exception:
                            # rowcount may be not reliable for some adapters; increment optimistically
                            inserted_total += 1

                    # commit after each chunk to persist progress
                    conn.commit()
                except Exception as e:
                    logger.exception("Erro ao processar chunk %s (parent_id=%s): %s", chunk_index, record_id, e)
                    if conn:
                        conn.rollback()

        logger.info(
            "Embeddings/chunks gerados e salvos para tabela '%s'. Inseridos: %d. Falhas de embedding: %d",
            table_name,
            inserted_total,
            failed_embeddings,
        )

    except Exception as e:
        logger.exception("Erro ao processar a tabela %s: %s", table_name, e)
        if conn:
            conn.rollback()
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def main():
    logger.info("Iniciando geração de embeddings/chunks para a tabela 'blog_posts'...")
    process_table("blog_posts", "content_text")
    logger.info("Iniciando geração de embeddings/chunks para a tabela 'products'...")
    process_table("products", "description_text")
    logger.info("Iniciando geração de embeddings/chunks para a tabela 'faqs'...")
    process_table("faqs", "answer_text")


if __name__ == "__main__":
    main()
