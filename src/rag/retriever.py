from typing import List, Dict, Any, Optional
import re
from urllib.parse import urlparse

STOPWORDS = {
    'para', 'pela', 'pelo', 'pelas', 'pelos', 'sobre', 'entre', 'como', 'quando', 'neste', 'nesta', 'nessa', 'nesses', 'nesse', 'com', 'mais', 'menos', 'pois', 'para', 'desta', 'deste', 'cada',
    # Termos pouco informativos para ranqueamento lexical
    'moda'
}
import os

import psycopg
from psycopg import sql as psql
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from .db_manager import get_connection_pool
from src.utils.logger import get_logger
from src.config.settings import get_settings

logger = get_logger(__name__)


class Retriever:
    """
    Encapsula a lógica para buscar informações no banco de dados,
    seja por vetores (busca semântica) ou por palavras-chave (busca lexical).
    """

    def __init__(self):
        # O Retriever deve usar o usuário de somente leitura 'ia_agent'
        # e NUNCA deve tentar criar extensões (is_superuser=False).
        settings = get_settings()
        self.pool = get_connection_pool(
            user=(settings.DB_IA_USER or settings.DB_USER),
            password=(settings.DB_IA_PASSWORD or settings.DB_PASSWORD),
            is_superuser=False,
        )
        # Informações de depuração da última busca executada
        self.debug_info: Dict[str, Any] = {
            "last_keyword": None,
            "last_vector": None,
        }

    def close(self):
        """Mantido por compatibilidade; o pool é fechado no shutdown da aplicação."""
        pass

    def __del__(self):
        """Fallback para compatibilidade; conexões são geridas pelo pool."""
        try:
            self.close()
        except Exception:
            pass

    def _enrich_results(self, results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Enriquece os resultados da busca nos chunks com os dados completos
        das tabelas originais (products, blog_posts) usando um JOIN implícito.
        """
        if not results:
            logger.debug("[Enricher] Nenhum resultado para enriquecer.")
            return []

        enriched_results = []
        # Agrupa os IDs por tabela de origem (dinâmico: suporta novas tabelas como 'faqs')
        ids_by_table: Dict[str, List[int]] = {}
        for res in results:
            table = res.get("table")
            parent_id = res.get("id")
            if not table or parent_id is None:
                continue
            ids_by_table.setdefault(str(table), []).append(parent_id)

        logger.debug(f"[Enricher] IDs para enriquecer, agrupados por tabela: {ids_by_table}")

        # Busca os dados completos para cada tabela
        full_data_map = {}
        with self.pool.connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                for table, ids in ids_by_table.items():
                    if not ids:
                        continue
                    # Usamos SELECT * para garantir que todos os campos futuros sejam incluídos
                    query = psql.SQL("SELECT * FROM {} WHERE id = ANY(%s)").format(psql.Identifier(table))
                    # Substituímos o uso de mogrify por uma formatação de log mais robusta
                    # que não depende de um método inconsistente entre versões/pools.
                    log_query_str = f"SELECT * FROM {table} WHERE id = ANY([...])"
                    logger.debug(f"[Enricher] Executando query: {log_query_str} com {len(ids)} IDs.")
                    cur.execute(query, (ids,))
                    for row in cur.fetchall():
                        full_data_map[(table, row["id"])] = row

        # Combina os dados completos com os resultados originais da busca
        for res in results:
            full_data = full_data_map.get((res.get("table"), res.get("id")))
            if full_data:
                # O metadata do chunk é substituído pelos dados completos da tabela original
                logger.debug(
                    f"[Enricher] Mapeando chunk (parent_id={res.get('id')}) para dados completos do produto '{full_data.get('name')}'."
                )
                res["metadata"] = full_data
                enriched_results.append(res)

        logger.debug(f"[Enricher] Retornando {len(enriched_results)} resultados enriquecidos.")
        return enriched_results

    def get_business_context(self) -> Dict[str, Any]:
        """
        Busca informações de contexto de negócio do banco de dados para "alimentar" o agente.
        - Lista de categorias de produtos distintas.
        - Amostra de nomes e descrições de produtos.
        """
        context = {"categories": [], "product_samples": []}
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    # 1. Buscar categorias distintas
                    cur.execute("SELECT DISTINCT category FROM products WHERE category IS NOT NULL ORDER BY category;")
                    categories = cur.fetchall()
                    context["categories"] = [row["category"] for row in categories]

                    # 2. Buscar amostra de produtos (ex: 20 mais recentes)
                    cur.execute(
                        "SELECT name, description_text FROM products WHERE description_text IS NOT NULL ORDER BY id DESC LIMIT 20;"
                    )
                    samples = cur.fetchall()
                    context["product_samples"] = [
                        f"- {row['name']}: {row['description_text'][:100]}..." for row in samples
                    ]

            logger.info(
                f"Contexto de negócio carregado: {len(context['categories'])} categorias, {len(context['product_samples'])} amostras."
            )
        except (psycopg.Error, Exception) as e:
            logger.error(f"Erro ao carregar contexto de negócio: {e}", exc_info=True)
        return context

    def vector_search(
        self,
        query_embedding: Optional[List[float]] = None,
        table_name: str = "",
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        results = []
        if not query_embedding:
            logger.warning("Nenhum embedding recebido para busca vetorial; retornando lista vazia.")
            return results

        try:
            with self.pool.connection() as conn:
                conn.autocommit = True
                register_vector(conn)
                with conn.cursor(row_factory=dict_row) as cur:
                    # A busca vetorial agora é feita diretamente na tabela de chunks.
                    # A cláusula WHERE parent_table = %s filtra por produtos ou blog.
                    sql_query = psql.SQL(
                        """
                        SELECT parent_id as id, chunk_text as description, metadata, 1 - (embedding <=> CAST(%s AS vector)) AS similarity
                        FROM document_chunks
                        WHERE parent_table = %s
                        ORDER BY similarity DESC
                        LIMIT %s;
                        """
                    )
                    # pgvector com psycopg 3 espera um array numpy ou uma lista
                    log_query = " ".join(sql_query.as_string(conn).split())
                    logger.debug(
                        "Executando SQL (vector_search) com limite %s. Query: %s",
                        limit,
                        log_query,
                    )
                    cur.execute(sql_query, (query_embedding, table_name, limit))
                    rows = cur.fetchall()
                    for row in rows:
                        row["table"] = table_name
                        results.append(row)
                    logger.info(
                        f"Busca vetorial em 'document_chunks' (filtrado por '{table_name}') retornou {len(results)} resultados."
                    )
                    # Enriquece os resultados com dados completos
                    results = self._enrich_results(results)
                    # Atualiza debug
                    self.debug_info["last_vector"] = {
                        "table": table_name,
                        "limit": limit,
                        "results": len(results),
                    }
        except (psycopg.Error, Exception) as e:
            logger.error(f"Erro durante a busca vetorial em '{table_name}': {e}", exc_info=True)
        return results

    def keyword_search(
        self,
        query: str,
        table_name: str,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        results = []
        # --- Adicionado: Lógica para busca por ID ---
        # --- MODIFICADO: Lógica para busca por ID para aceitar float ---
        # Tenta converter a query para um número. Se conseguir, é uma busca por ID.
        is_id_search = False
        product_id = None
        try:
            product_id = int(float(query))  # Converte para float primeiro, depois para int
            is_id_search = True
            limit = 1  # A busca por ID deve retornar apenas 1 resultado
        except (ValueError, TypeError):
            is_id_search = False
        # -------------------------------------------

        try:
            with self.pool.connection() as conn:
                conn.autocommit = True
                register_vector(conn)
                with conn.cursor(row_factory=dict_row) as cur:
                    # Se for uma busca por ID, consultamos a tabela original de produtos
                    if is_id_search and table_name == "products":
                        assert product_id is not None
                        sql_query = psql.SQL("SELECT * FROM products WHERE id = %s LIMIT %s;")
                        params = [product_id, limit]
                        logger.info(f"Executando busca por ID de produto: {product_id}")
                        # Depuração: modo ID
                        self.debug_info["last_keyword"] = {
                            "query": query,
                            "mode": "id",
                            "table": table_name,
                            "terms": [],
                            "used_fallback": False,
                        }
                    else:
                        # Busca por palavra-chave: aplica AND entre termos significativos
                        # Ex.: 'renda para moda noiva' -> ILIKE '%renda%' AND ILIKE '%moda%' AND ILIKE '%noiva%'
                        raw_terms = re.split(r"\s+", query or "")
                        terms = []
                        for t in raw_terms:
                            s = t.strip().lower()
                            if len(s) >= 3 and s not in STOPWORDS:
                                terms.append(s)
                        if not terms:
                            base = (query or "").strip().lower()
                            if base:
                                terms = [base]
                        # Expansão simples: se falamos de noiva(s), inclua 'vestido' para melhorar recall no blog
                        if table_name == "blog_posts" and ("noiva" in terms or "noivas" in terms):
                            if "vestido" not in terms and "vestidos" not in terms:
                                terms.append("vestido")
                        where_parts = [psql.SQL("chunk_text ILIKE %s") for _ in terms]
                        where_sql = psql.SQL(" AND ").join(where_parts)
                        sql_query = psql.SQL(
                            """
                            SELECT parent_id as id, chunk_text as description, metadata
                            FROM document_chunks
                            WHERE parent_table = %s AND 
                            """
                        ) + where_sql + psql.SQL(" LIMIT %s;")

                        params = [table_name] + [f"%{t}%" for t in terms] + [limit]
                        logger.info(
                            "Executando busca por palavra-chave AND. termos=%s, tabela='%s'",
                            terms,
                            table_name,
                        )
                        # Depuração: modo lexical inicial (antes do fallback)
                        self.debug_info["last_keyword"] = {
                            "query": query,
                            "mode": "keyword",
                            "table": table_name,
                            "terms": list(terms),
                            "used_fallback": False,
                        }

                    log_query = " ".join(sql_query.as_string(conn).split())
                    logger.debug(
                        "Executando SQL (keyword_search) para query: '%s'. Query: %s",
                        query,
                        log_query,
                    )
                    cur.execute(sql_query, params)
                    rows = cur.fetchall()
                    for row in rows:
                        row["table"] = table_name
                        results.append(row)
                    logger.info(f"Busca por palavra-chave em '{table_name}' retornou {len(results)} resultados.")

                    # Para buscas que não são por ID, enriquecemos os resultados
                    if not is_id_search:
                        results = self._enrich_results(results)

                    # Reordenação leve para PRODUTOS quando a intenção aparenta ser 'renda para noiva'
                    try:
                        if not is_id_search and table_name == "products":
                            qlow = (query or "").lower()
                            prefer_bridal_lace = ("renda" in qlow) and ("noiva" in qlow or "vestido" in qlow or "vestidos" in qlow)
                            if prefer_bridal_lace and results:
                                def _score(prod: Dict[str, Any]) -> int:
                                    meta = prod.get("metadata") or {}
                                    name = (meta.get("name") or meta.get("title") or "").lower()
                                    cat = (meta.get("category") or "").lower()
                                    desc = (meta.get("description_text") or prod.get("description") or "").lower()
                                    td = meta.get("technical_data") or {}
                                    linha = (td.get("Linha") or td.get("linha") or "").lower()
                                    colors = meta.get("colors") or []
                                    color_names = ",".join([str(c.get("name") or "").lower() for c in colors if isinstance(c, dict)])
                                    s = 0
                                    if "renda" in name: s += 5
                                    if "renda" in cat: s += 4
                                    if "renda" in linha: s += 6
                                    if any(x in desc for x in ["noiva", "vestido", "vestidos"]): s += 2
                                    if any(x in color_names for x in ["branco", "off-white", "ivory", "marfim"]): s += 1
                                    return s
                                results.sort(key=_score, reverse=True)
                    except Exception:
                        pass

                    # Fallback específico para BLOG: se poucos resultados, tenta AND em blog_posts.content_text
                    if table_name == "blog_posts":
                        MIN_BLOG_RESULTS = 4
                        if len(results) < MIN_BLOG_RESULTS:
                            logger.info(
                                "[Fallback BLOG] resultados=%s abaixo de %s; tentando AND em blog_posts.content_text",
                                len(results), MIN_BLOG_RESULTS,
                            )
                            # Estratégia: para consultas com noiva/vestido, exige 'renda' e (noiva OU vestido)
                            lower_terms = set([t.lower() for t in terms])
                            renda_term = [t for t in terms if t.lower() == "renda"]
                            nv_terms = [t for t in terms if t.lower() in ("noiva", "noivas", "vestido", "vestidos")]
                            if renda_term and nv_terms:
                                must_parts = [psql.SQL("content_text ILIKE %s") for _ in renda_term]
                                nv_parts = [psql.SQL("content_text ILIKE %s") for _ in nv_terms]
                                where_sql = psql.SQL(" AND ").join(must_parts) + psql.SQL(" AND (") + psql.SQL(" OR ").join(nv_parts) + psql.SQL(")")
                                bsql = psql.SQL("SELECT id, title, url, featured_image_url, content_text FROM blog_posts WHERE ") + where_sql + psql.SQL(
                                    " ORDER BY id LIMIT %s;"
                                )
                                bparams = [f"%{t}%" for t in renda_term] + [f"%{t}%" for t in nv_terms] + [limit]
                            else:
                                parts = [psql.SQL("content_text ILIKE %s") for _ in terms]
                                where_sql = psql.SQL(" AND ").join(parts) if parts else psql.SQL("TRUE")
                                bsql = psql.SQL("SELECT id, title, url, featured_image_url, content_text FROM blog_posts WHERE ") + where_sql + psql.SQL(
                                    " ORDER BY id LIMIT %s;"
                                )
                                bparams = [f"%{t}%" for t in terms] + [limit]
                            cur.execute(bsql, bparams)
                            extra = cur.fetchall() or []
                            seen = {(r.get("table"), r.get("id")) for r in results}
                            for row in extra:
                                key = ("blog_posts", row["id"])
                                if key in seen:
                                    continue
                                results.append(
                                    {
                                        "id": row["id"],
                                        "table": "blog_posts",
                                        "description": row.get("content_text"),
                                        "metadata": row,
                                    }
                                )
                            # Marca no debug que houve fallback
                            if self.debug_info.get("last_keyword"):
                                self.debug_info["last_keyword"]["used_fallback"] = True

        except (psycopg.Error, Exception) as e:
            logger.error(f"Erro durante a busca por palavra-chave em '{table_name}': {e}", exc_info=True)
        # Atualiza quantidade final de resultados no debug
        if self.debug_info.get("last_keyword"):
            self.debug_info["last_keyword"]["results"] = len(results)
        return results

    def get_by_id(self, table_name: str, record_id: int) -> Optional[Dict[str, Any]]:
        """Busca um registro completo por ID na tabela especificada."""
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(psql.SQL("SELECT * FROM {} WHERE id = %s;").format(psql.Identifier(table_name)), (record_id,))
                    row = cur.fetchone()
                    return row
        except Exception as e:
            logger.error("Falha em get_by_id(%s, %s): %s", table_name, record_id, e)
        return None

    def fetch_products_catalog(self, limit: int = 500) -> List[Dict[str, Any]]:
        """
        Retorna linhas completas de `products` para filtros estruturados em memória.
        """
        rows: List[Dict[str, Any]] = []
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT * FROM products ORDER BY id LIMIT %s;", (int(limit),))
                    rows = cur.fetchall() or []
        except Exception as e:
            logger.error("Falha ao carregar catálogo de products: %s", e)
        return rows

    def get_related_products_for_blog(self, blog_post_id: int, limit: int = 4) -> List[Dict[str, Any]]:
        """
        Retorna produtos relacionados pré-computados para um post, ordenados por score desc.
        """
        rows: List[Dict[str, Any]] = []
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(
                        """
                        SELECT p.* , r.score
                        FROM blog_product_relations r
                        JOIN products p ON p.id = r.product_id
                        WHERE r.blog_post_id = %s
                        ORDER BY r.score DESC NULLS LAST, p.id
                        LIMIT %s;
                        """,
                        (blog_post_id, limit),
                    )
                    rows = cur.fetchall()
        except Exception as e:
            logger.error("Falha ao obter related_products para blog_post_id=%s: %s", blog_post_id, e)
        return rows

    def get_products_linked_in_blog_post(self, blog_post_id: int, limit: int = 8) -> List[Dict[str, Any]]:
        """
        Extrai produtos explicitamente LINKADOS no HTML do post do blog (content_html) e
        retorna os registros correspondentes da tabela `products`.

        A correspondência é feita procurando âncoras cujo href contenha o caminho
        "/produtos/" ou "/pt-br/produtos/". Para cada link, extraímos o caminho
        canônico (ignorando domínio, protocolo e query) e procuramos por URLs de
        produto que contenham esse caminho.
        """
        def canonical_path(href: str) -> Optional[str]:
            try:
                href = (href or "").strip()
                if not href:
                    return None
                # Aceita relativo ou absoluto
                parsed = urlparse(href if "://" in href else "http://dummy" + href)
                path = (parsed.path or "").strip()
                if not path:
                    return None
                # Normaliza removendo barras finais e mantendo tudo minúsculo
                path = re.sub(r"/+", "/", path.lower()).rstrip("/")
                # Interessam apenas caminhos contendo '/produtos/' ou '/produto/'
                if "/produtos/" not in path and "/produto/" not in path:
                    return None
                # Mantém o sufixo a partir de '/produtos/' (ou '/produto/') para tornar a busca mais robusta
                idx = path.find("/produtos/") if "/produtos/" in path else path.find("/produto/")
                return path[idx:]
            except Exception:
                return None

        raw_rows: List[Dict[str, Any]] = []
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT content_html FROM blog_posts WHERE id = %s;", (blog_post_id,))
                    row = cur.fetchone()
                    if not row:
                        return []
                    html: str = row.get("content_html") or ""
                    if not html:
                        return []

                    # Extrai todos hrefs
                    hrefs = re.findall(r"href=\"([^\"]+)\"", html, flags=re.IGNORECASE)
                    paths: List[str] = []
                    for h in hrefs:
                        cp = canonical_path(h)
                        if cp and cp not in paths:
                            paths.append(cp)

                    if not paths:
                        return []

                    # Monta WHERE url ILIKE %s para cada caminho
                    parts = [psql.SQL("url ILIKE %s") for _ in paths]
                    where_sql = psql.SQL(" OR ").join(parts)
                    psql_query = psql.SQL("SELECT * FROM products WHERE ") + where_sql + psql.SQL(" ORDER BY id LIMIT %s;")
                    like_params = [f"%{p}%" for p in paths] + [limit]
                    cur.execute(psql_query, like_params)
                    products = cur.fetchall() or []

                    # Converte para o formato de resultados brutos compatível com o normalizador
                    for p in products:
                        raw_rows.append(
                            {
                                "id": p.get("id"),
                                "table": "products",
                                "description": p.get("description_text"),
                                "metadata": p,
                            }
                        )
        except Exception as e:
            logger.warning("Falha ao extrair produtos linkados no blog_post_id=%s: %s", blog_post_id, e)
        return raw_rows

    def get_blog_posts_linking_product(self, product_id: int, limit: int = 5) -> List[Dict[str, Any]]:
        """
        Retorna posts de blog cujo `content_html` contenha links para o produto informado.

        Estratégia:
        - Obtém a URL do produto (products.url)
        - Extrai o caminho canônico e o slug final; busca posts onde `content_html ILIKE`:
          '%/produtos/%slug%' OU '%/produto/%slug%' OU '%slug%'.
        """
        rows: List[Dict[str, Any]] = []
        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    # 'products' não possui coluna 'title'; o nome correto é 'name'
                    cur.execute("SELECT id, url, name FROM products WHERE id = %s;", (product_id,))
                    prod = cur.fetchone()
                    if not prod:
                        return []
                    purl = (prod.get("url") or "").strip()
                    if not purl:
                        return []
                    try:
                        pu = urlparse(purl)
                        path = re.sub(r"/+", "/", (pu.path or "").lower()).rstrip("/")
                    except Exception:
                        path = ""
                    slug = ""
                    if path:
                        parts = [seg for seg in path.split("/") if seg]
                        if parts:
                            slug = parts[-1]
                    patterns = []
                    if slug:
                        patterns.extend([
                            f"%/produtos/%{slug}%",
                            f"%/produto/%{slug}%",
                            f"%{slug}%",
                        ])
                    if path:
                        patterns.append(f"%{path}%")
                    if not patterns:
                        return []
                    where = psql.SQL(" OR ").join([psql.SQL("content_html ILIKE %s") for _ in patterns])
                    q = psql.SQL("SELECT id, title, url, featured_image_url, content_text FROM blog_posts WHERE ") + where + psql.SQL(" ORDER BY id DESC LIMIT %s;")
                    cur.execute(q, patterns + [limit])
                    posts = cur.fetchall() or []
                    for b in posts:
                        rows.append(
                            {
                                "id": b.get("id"),
                                "table": "blog_posts",
                                "description": b.get("content_text"),
                                "metadata": b,
                            }
                        )
        except Exception as e:
            logger.warning("Falha ao localizar posts que linkam product_id=%s: %s", product_id, e)
        return rows
