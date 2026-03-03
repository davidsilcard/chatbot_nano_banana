#!/usr/bin/env python3
import os
import sys
import json
import re
from typing import List, Dict, Any, Optional

# Adiciona o diretório raiz do projeto ao sys.path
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


def parse_links(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    parts = [p.strip() for p in str(raw).split("|") if p and p.strip()]
    return parts


def parse_tags(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    # aceita separação por ';' (padrão do arquivo) e também vírgula
    sep = ";" if ";" in raw else ","
    tags = [t.strip().lower() for t in str(raw).split(sep) if t and t.strip()]
    # remove duplicadas mantendo ordem
    seen = set()
    out: List[str] = []
    for t in tags:
        if t not in seen:
            out.append(t)
            seen.add(t)
    return out


def status_map(s: Optional[str]) -> str:
    s = (s or "").strip().lower()
    if s in ("ok", "published", "publicado"):
        return "published"
    if s in ("needs_input", "draft", "rascunho"):
        return "draft"
    return "draft"


def upsert_faq(record: Dict[str, Any]) -> None:
    conn = get_db_connection(is_superuser=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO faqs (question, answer_text, tags, url_slug, source_url, status, last_updated)
                VALUES (%s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (url_slug) DO UPDATE
                  SET question = EXCLUDED.question,
                      answer_text = EXCLUDED.answer_text,
                      tags = EXCLUDED.tags,
                      source_url = EXCLUDED.source_url,
                      status = EXCLUDED.status,
                      last_updated = NOW(),
                      updated_at = NOW();
                """,
                (
                    record.get("question"),
                    record.get("answer_text"),
                    record.get("tags", []),
                    record.get("url_slug"),
                    record.get("source_url"),
                    record.get("status", "published"),
                ),
            )
    finally:
        try:
            conn.close()
        except Exception:
            pass


def load_json_records(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("O arquivo JSON deve conter uma lista de objetos.")
    return data


def transform_item(item: Dict[str, Any]) -> Dict[str, Any]:
    pid = (item.get("id") or "").strip()
    question = (item.get("primary_question") or "").strip()
    answer = (item.get("answer") or "").strip()
    alt = (item.get("alt_questions") or "").strip()
    links = parse_links(item.get("links"))
    tags = parse_tags(item.get("tags"))
    status = status_map(item.get("status"))

    # url_slug: preferir id; fallback para slug da pergunta
    url_slug = slugify(pid) if pid else slugify(question)

    # Opcional: enriquecer a resposta com variações para melhorar recall sem duplicar registros
    if alt:
        answer_full = f"{answer}\n\nVariações de busca: {alt}"
    else:
        answer_full = answer

    rec = {
        "question": question,
        "answer_text": answer_full,
        "tags": tags,
        "url_slug": url_slug,
        "source_url": links[0] if links else None,
        "status": status,
    }
    return rec


def main() -> None:
    # Usa variável de ambiente ou caminho padrão no repositório (raiz)
    default_path = os.path.join(project_root, "zanotti_faq_rag.json")
    json_path = os.getenv("FAQS_JSON_PATH", default_path)
    if len(sys.argv) > 1 and sys.argv[1]:
        json_path = sys.argv[1]

    if not os.path.exists(json_path):
        logger.warning("Arquivo JSON de FAQs não encontrado em %s. Pulando import.", json_path)
        return

    logger.info("Importando FAQs do JSON: %s", json_path)
    try:
        items = load_json_records(json_path)
    except Exception as e:
        logger.exception("Falha ao carregar JSON de FAQs: %s", e)
        raise

    count = 0
    for it in items:
        try:
            rec = transform_item(it)
            if not rec.get("question") or not rec.get("answer_text"):
                logger.warning("Registro ignorado por falta de question/answer_text. id=%s", it.get("id"))
                continue
            upsert_faq(rec)
            count += 1
        except Exception as e:
            logger.warning("Falha ao inserir registro id=%s: %s", it.get("id"), e)
    logger.info("Importadas/atualizadas %s FAQs (JSON).", count)


if __name__ == "__main__":
    main()

