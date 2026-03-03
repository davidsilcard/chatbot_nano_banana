#!/usr/bin/env python3
import os
import sys
import json
from datetime import datetime, timezone
from typing import Dict, List, Tuple

# Permite importar 'src' quando o script é executado diretamente
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.utils.logger import get_logger
from src.rag.db_manager import get_db_connection
from src.vision.vision_moderator import VisionModerator

logger = get_logger(__name__)


def ensure_columns(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS image_blocked_urls JSONB;")
        cur.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS image_moderated BOOLEAN DEFAULT FALSE;")
        cur.execute("ALTER TABLE products ADD COLUMN IF NOT EXISTS image_moderation_at TIMESTAMPTZ;")
        conn.commit()


def fetch_products(conn, remoderate_all: bool):
    with conn.cursor() as cur:
        if remoderate_all:
            cur.execute("SELECT id, image_urls FROM products ORDER BY id;")
        else:
            cur.execute(
                "SELECT id, image_urls FROM products WHERE COALESCE(image_moderated, FALSE)=FALSE ORDER BY id;"
            )
        return cur.fetchall()


def normalize_urls(image_urls) -> List[str]:
    if not image_urls:
        return []
    if isinstance(image_urls, list):
        return [u for u in image_urls if isinstance(u, str) and u]
    try:
        arr = json.loads(image_urls)
        return [u for u in arr if isinstance(u, str) and u]
    except Exception:
        return []


def update_product(conn, pid: int, safe: List[str], blocked: List[str]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE products
               SET image_urls = %s,
                   image_blocked_urls = %s,
                   image_moderated = TRUE,
                   image_moderation_at = %s
             WHERE id = %s
            """,
            (json.dumps(safe), json.dumps(blocked), datetime.now(timezone.utc), pid),
        )
    conn.commit()


def main():
    max_check = int(os.getenv("IMG_MOD_MAX_CHECK", "3"))
    remoderate_all = os.getenv("REMODERATE_ALL", "false").lower() in ("1", "true", "yes", "on")

    moderator = VisionModerator()
    if not moderator.is_enabled():
        logger.error("OPENAI_API_KEY não configurada ou SDK indisponível. Abortando moderação offline.")
        sys.exit(2)

    with get_db_connection() as conn:
        ensure_columns(conn)

        rows = fetch_products(conn, remoderate_all)
        logger.info("Iniciando moderação de imagens: %s produtos %s", len(rows), "(full)" if remoderate_all else "(pendentes)")

        url_cache: Dict[str, bool] = {}
        processed = 0
        changed = 0

        for (pid, image_urls) in rows:
            urls = normalize_urls(image_urls)
            if not urls:
                processed += 1
                update_product(conn, pid, [], [])
                continue

            safe: List[str] = []
            blocked: List[str] = []
            checks = 0
            for u in urls:
                if u in url_cache:
                    allowed = url_cache[u]
                else:
                    allowed = True
                    if checks < max_check:
                        try:
                            res = moderator.contains_person(image_url=u)
                            allowed = not res.blocked
                            checks += 1
                        except Exception as e:
                            logger.warning("Falha no moderador para %s: %s", u, e)
                    url_cache[u] = allowed
                (safe if allowed else blocked).append(u)

            if safe != urls or blocked:
                changed += 1
                update_product(conn, pid, safe, blocked)
            else:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE products SET image_moderated=TRUE, image_moderation_at=%s WHERE id=%s",
                        (datetime.now(timezone.utc), pid),
                    )
                conn.commit()

            processed += 1
            if processed % 50 == 0:
                logger.info("Progresso: %s/%s (alterados: %s)", processed, len(rows), changed)

        logger.info("Concluído. Processados: %s, Alterados: %s", processed, changed)


if __name__ == "__main__":
    main()
