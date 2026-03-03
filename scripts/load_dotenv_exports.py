#!/usr/bin/env python3
"""
Gera comandos `export` shell-safe a partir de um arquivo .env.

Regras:
- Valores são escapados com shlex.quote (não sofrem expansão de `$` pelo shell).
- Variáveis já definidas no ambiente atual NÃO são sobrescritas.
"""

from __future__ import annotations

import os
import shlex
import sys

from dotenv import dotenv_values


def main() -> int:
    dotenv_path = sys.argv[1] if len(sys.argv) > 1 else ".env"
    values = dotenv_values(dotenv_path)
    for key, value in values.items():
        if not key or value is None:
            continue
        if key in os.environ:
            continue
        print(f"export {key}={shlex.quote(str(value))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
