#!/usr/bin/env python3
import sys
import os
from tqdm import tqdm
from bs4 import BeautifulSoup

# Adiciona o diretório raiz do projeto ao sys.path para importações corretas
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def clean_html_content(html_text: str) -> str:
    """
    Usa BeautifulSoup para extrair texto puro de um conteúdo HTML.

    Args:
        html_text: O texto contendo HTML.

    Returns:
        O texto limpo, sem tags HTML.
    """
    if not html_text:
        return ""
    soup = BeautifulSoup(html_text, "html.parser")
    return soup.get_text(separator=" ", strip=True)


def process_table_cleaning(table_name: str, html_column: str, text_column: str, id_column: str = "id"):
    """
    Limpa o conteúdo HTML de uma tabela, preenchendo a coluna de texto puro.

    Melhorias realizadas:
      - Verifica se a coluna HTML existe e aborta a limpeza caso contrário.
      - Usa uma consulta COUNT(*) para obter total de linhas (para progress bar).
      - Usa uma transação ao declarar um cursor nomeado (server-side cursor) para
        evitar o erro "DECLARE CURSOR can only be used in transaction blocks".
    """
    try:
        conn = get_db_connection()
        if not conn:
            logger.error("Não foi possível obter conexão com o banco de dados.")
            return

        # Verifica se a coluna HTML existe na tabela; se não existir, aborta.
        try:
            with conn.cursor() as col_cur:
                col_cur.execute(
                    "SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s;",
                    (table_name, html_column),
                )
                if col_cur.fetchone() is None:
                    logger.info(
                        "A coluna '%s' não existe na tabela '%s'. Pulando limpeza para essa tabela.",
                        html_column,
                        table_name,
                    )
                    return
        except Exception as e:
            logger.exception("Erro ao verificar existência da coluna %s em %s: %s", html_column, table_name, e)
            return

        # Conta o total de registros a serem processados (para a barra de progresso)
        try:
            with conn.cursor() as count_cur:
                count_query = f"SELECT COUNT(*) FROM {table_name} WHERE {html_column} IS NOT NULL AND ({text_column} IS NULL OR {text_column} = '');"
                count_cur.execute(count_query)
                total_rows = count_cur.fetchone()[0] or 0
        except Exception as e:
            logger.exception("Erro ao contar registros para limpeza em %s: %s", table_name, e)
            return

        if total_rows == 0:
            logger.info(f"Nenhum registro para limpar na tabela '{table_name}'.")
            return

        logger.info(f"Encontrados {total_rows} registros para limpar em '{table_name}'.")

        # Declara um cursor do lado do servidor dentro de uma transação.
        # Em psycopg3 é necessário estar dentro de uma transação para usar cursores nomeados.
        try:
            with conn.transaction():
                with conn.cursor(name=f"cleaner_cursor_{table_name}") as cur:
                    cur.itersize = 100  # número de linhas buscadas por lote
                    query = f"SELECT {id_column}, {html_column} FROM {table_name} WHERE {html_column} IS NOT NULL AND ({text_column} IS NULL OR {text_column} = '') ORDER BY {id_column};"
                    cur.execute(query)

                    # Itera sobre o cursor nomeado em lotes
                    with tqdm(cur, total=total_rows, desc=f"Limpando {table_name}") as pbar:
                        for row in pbar:
                            record_id, html_content = row
                            cleaned_text = clean_html_content(html_content)
                            # Atualiza o registro dentro da mesma transação
                            with conn.cursor() as update_cur:
                                update_cur.execute(
                                    f"UPDATE {table_name} SET {text_column} = %s WHERE {id_column} = %s;",
                                    (cleaned_text, record_id),
                                )
                # Commit da transação é automático ao sair do with conn.transaction()
            logger.info(f"Limpeza concluída para {total_rows} registros em '{table_name}'.")
        except Exception as e:
            logger.exception("Erro durante a limpeza em transação para %s: %s", table_name, e)
            # Se ocorrer, a transação será revertida automaticamente ao sair do contexto.
    except Exception as e:
        logger.error(f"Erro ao limpar a tabela {table_name}: {e}", exc_info=True)
    finally:
        try:
            if conn:
                conn.close()
        except Exception:
            logger.exception("Falha ao fechar a conexão com o banco de dados.")


def main() -> None:
    """Ponto de entrada para limpeza de conteúdo HTML → texto puro."""
    logger.info("Iniciando processo de limpeza de dados...")
    # blog_posts: content_html → content_text
    process_table_cleaning("blog_posts", "content_html", "content_text")
    # products: só limpa se existir 'description_html' (na maioria dos casos não existe)
    process_table_cleaning("products", "description_html", "description_text")
    logger.info("Processo de limpeza de dados finalizado.")


if __name__ == "__main__":
    main()
