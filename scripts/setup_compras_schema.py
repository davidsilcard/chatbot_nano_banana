#!/usr/bin/env python3
"""Cria/verifica a tabela de compras fictícias."""

import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.compras import ensure_compras_table  # noqa: E402


def main() -> None:
    ensure_compras_table()


if __name__ == "__main__":
    main()

