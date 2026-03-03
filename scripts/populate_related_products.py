#!/usr/bin/env python3
import sys
import os
import json
from bs4 import BeautifulSoup, Tag
from typing import List, Dict, Optional
from urllib.parse import urlparse

# Adiciona o diretório raiz do projeto ao sys.path
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def extract_zanotti_product_urls(html_text: str) -> List[str]:
    """
    Extrai URLs relacionados a produtos Zanotti de um conteúdo HTML.
    
    Args:
        html_text: O texto HTML a ser analisado.
    
    Returns:
        Lista de URLs únicos que começam com 'http://zanotti.com.br/pt-br/produtos/'
    """
    if not html_text:
        return []
    
    soup = BeautifulSoup(html_text, "html.parser")
    product_links = set()
    
    for link in soup.find_all("a"):
        if isinstance(link, Tag):
            href = link.get("href")
            if isinstance(href, str) and href and href.startswith("http://zanotti.com.br/pt-br/produtos/"):
                product_links.add(href)
    
    return list(product_links)


def process_blog_product_relations(conn, table_name: str = "blog_posts", html_column: str = "content_html", relation_column: str = "produtos_relacionados", id_column: str = "id"):
    """
    Processa posts do blog para extrair e atualizar URLs de produtos relacionados.
    
    Args:
        conn: Conexão com o banco de dados.
        table_name: Nome da tabela a ser processada.
        html_column: Nome da coluna com conteúdo HTML.
        relation_column: Nome da coluna para armazenar URLs de produtos relacionados.
        id_column: Nome da coluna de identificação.
    """
    try:
        # Verifica se a coluna de relacionamento existe
        with conn.cursor() as col_cur:
            col_cur.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s;",
                (table_name, relation_column),
            )
            if col_cur.fetchone() is None:
                logger.info("A coluna '%s' não existe na tabela '%s'. Pulando processamento.", relation_column, table_name)
                return
        
        # Conta registros a serem processados
        with conn.cursor() as count_cur:
            count_query = f"SELECT COUNT(*) FROM {table_name} WHERE {html_column} IS NOT NULL AND ({relation_column} IS NULL OR {relation_column} = '[]'::jsonb);"
            count_cur.execute(count_query)
            total_rows = count_cur.fetchone()[0] or 0
        
        if total_rows == 0:
            logger.info("Nenhum registro para processar na tabela '%s'.", table_name)
            return
        
        logger.info("Encontrados %s registros para atualizar em '%s'.", total_rows, table_name)
        
        # Processa registros
        with conn.transaction():
            with conn.cursor(name="product_relations_cursor") as cur:
                cur.itersize = 100
                query = f"SELECT {id_column}, {html_column} FROM {table_name} WHERE {html_column} IS NOT NULL AND ({relation_column} IS NULL OR {relation_column} = '[]'::jsonb) ORDER BY {id_column};"
                cur.execute(query)
                
                # Processa resultados
                with cur as pbar:
                    for row in pbar:
                        record_id, html_content = row
                        product_urls = extract_zanotti_product_urls(html_content)
                        
                        # Atualiza registro
                        with conn.cursor() as update_cur:
                            update_cur.execute(
                                f"UPDATE {table_name} SET {relation_column} = %s WHERE {id_column} = %s;",
                                (json.dumps(product_urls), record_id),
                            )
                        logger.debug("Post %s atualizado com %s URLs de produtos.", record_id, len(product_urls))
            
        logger.info("Processamento concluído. Atualizados %s registros em '%s'.", total_rows, table_name)

    except Exception as e:
        logger.error("Erro durante o processamento de '%s': %s", table_name, e)
        conn.rollback()
    finally:
        try:
            if conn:
                conn.close()
        except Exception:
            logger.exception("Falha ao fechar a conexão com o banco de dados.")


def main():
    """Ponto de entrada para extração e atualização de URLs de produtos relacionados."""
    logger.info("Iniciando extração de URLs de produtos relacionados.")
    conn = get_db_connection()
    if conn:
        process_blog_product_relations(conn)
        conn.close()
    logger.info("Processamento de URLs de produtos finalizado.")


if __name__ == "__main__":
    main()
