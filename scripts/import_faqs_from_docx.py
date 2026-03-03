#!/usr/bin/env python3
import os
import sys
import re
from typing import Iterable, Tuple, Optional, List

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.db_manager import get_db_connection
from src.utils.logger import get_logger

logger = get_logger(__name__)


def slugify(text: str) -> str:
    t = (text or "").strip().lower()
    t = re.sub(r"[^a-z0-9\-\s_]+", "", t)
    t = t.replace("_", " ")
    t = re.sub(r"\s+", "-", t)
    return t[:120]


def iter_docx_qa(path: str) -> Iterable[Tuple[str, str]]:
    try:
        from docx import Document  # type: ignore
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            "python-docx não está instalado. Instale com 'pip install python-docx' ou exporte o arquivo para CSV."
        ) from e

    doc = Document(path)
    q: Optional[str] = None
    a_parts: List[str] = []

    def flush() -> Optional[Tuple[str, str]]:
        nonlocal q, a_parts
        if q and any(p.strip() for p in a_parts):
            ans = "\n".join(a_parts).strip()
            qq = q.strip()
            q = None
            a_parts = []
            return qq, ans
        return None

    for p in doc.paragraphs:
        text = (p.text or "").strip()
        if not text:
            continue
        # Heurística simples: linhas que terminam em '?' tratadas como perguntas
        if text.endswith("?"):
            prev = flush()
            if prev:
                yield prev
            q = text
        else:
            a_parts.append(text)
    last = flush()
    if last:
        yield last


def upsert_faq(question: str, answer: str, url_slug: Optional[str] = None) -> None:
    conn = get_db_connection(is_superuser=True)
    try:
        with conn.cursor() as cur:
            slug = url_slug or slugify(question)
            cur.execute(
                """
                INSERT INTO faqs (question, answer_text, url_slug, status, last_updated)
                VALUES (%s, %s, %s, 'published', NOW())
                ON CONFLICT (url_slug) DO UPDATE
                  SET question = EXCLUDED.question,
                      answer_text = EXCLUDED.answer_text,
                      last_updated = NOW();
                """,
                (question, answer, slug),
            )
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main(docx_path: str) -> None:
    logger.info("Importando FAQs de %s", docx_path)
    count = 0
    for q, a in iter_docx_qa(docx_path):
        upsert_faq(q, a)
        count += 1
    logger.info("Importadas/atualizadas %s FAQs.", count)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python scripts/import_faqs_from_docx.py CAMINHO/arquivo.docx")
        sys.exit(1)
    main(sys.argv[1])

