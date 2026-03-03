#!/usr/bin/env python3
"""
Script utilitário para garantir a existência da tabela de clientes fictícios.

Pode ser executado manualmente antes de subir o backend ou acoplado a
pipelines futuros.
"""

import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.clientes import ensure_clientes_table  # noqa: E402


def main() -> None:
    ensure_clientes_table()


if __name__ == "__main__":
    main()
