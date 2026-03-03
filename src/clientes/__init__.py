"""Utilities e ações relacionadas ao cadastro fictício de clientes (CNPJ)."""

from .actions import (
    ensure_clientes_table,
    get_cliente_by_cnpj,
    upsert_cliente,
    list_clientes,
)

__all__ = [
    "ensure_clientes_table",
    "get_cliente_by_cnpj",
    "upsert_cliente",
    "list_clientes",
]
