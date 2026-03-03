#!/usr/bin/env python3
"""
Script de diagnóstico para identificar transações/locks que podem estar
bloqueando TRUNCATE na tabela `products`.

Ele reutiliza a lógica de conexão do projeto (src.rag.db_manager.get_db_connection)
para garantir que conecta com as mesmas credenciais/host que o script original.
"""
import json
import sys
from datetime import datetime

from src.rag.db_manager import get_db_connection

QUERIES = {
    "pg_stat_activity": """
        SELECT pid, usename, application_name, client_addr, state, query_start,
               wait_event_type, wait_event, state_change, query
        FROM pg_stat_activity
        ORDER BY query_start DESC;
    """,
    "blockers": """
        SELECT
          blocked.pid AS blocked_pid,
          blocked.usename AS blocked_user,
          blocked.query AS blocked_query,
          blocking.pid AS blocking_pid,
          blocking.usename AS blocking_user,
          blocking.query AS blocking_query,
          blocking.query_start AS blocking_query_start
        FROM pg_stat_activity blocked
        JOIN pg_locks blocked_locks ON blocked.pid = blocked_locks.pid
        JOIN pg_locks blocking_locks ON
          blocked_locks.locktype = blocking_locks.locktype
          AND blocked_locks.database IS NOT DISTINCT FROM blocking_locks.database
          AND blocked_locks.relation IS NOT DISTINCT FROM blocking_locks.relation
          AND blocking_locks.granted = true
        JOIN pg_stat_activity blocking ON blocking.pid = blocking_locks.pid
        WHERE NOT blocked_locks.granted;
    """,
    "locks_on_products": """
        SELECT l.locktype, l.mode, l.granted, c.relname, a.pid, a.usename, a.state, a.query, a.query_start
        FROM pg_locks l
        LEFT JOIN pg_class c ON l.relation = c.oid
        LEFT JOIN pg_stat_activity a ON l.pid = a.pid
        WHERE c.relname = 'products';
    """,
    "locks_all": """
        SELECT l.locktype, l.mode, l.granted, c.relname, a.pid, a.usename, a.state, a.query, a.query_start
        FROM pg_locks l
        LEFT JOIN pg_class c ON l.relation = c.oid
        LEFT JOIN pg_stat_activity a ON l.pid = a.pid
        ORDER BY c.relname NULLS FIRST;
    """
}


def run():
    try:
        conn = get_db_connection()
    except Exception as e:
        print("ERRO: Não foi possível estabelecer conexão com o banco de dados:", e, file=sys.stderr)
        sys.exit(2)

    try:
        with conn.cursor() as cur:
            results = {}
            for name, q in QUERIES.items():
                try:
                    cur.execute(q)
                    cols = [d[0] for d in cur.description] if cur.description else []
                    rows = cur.fetchall()
                    results[name] = {"columns": cols, "rows": rows}
                except Exception as e:
                    results[name] = {"error": str(e)}
            # Print a readable JSON with timestamps
            output = {
                "generated_at": datetime.utcnow().isoformat() + "Z",
                "results": results,
            }
            print(json.dumps(output, default=str, indent=2))
    finally:
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    run()
