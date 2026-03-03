"""Ações e utilitários do módulo de compras (histórico de pedidos fictícios)."""

from .actions import (
    ensure_compras_table,
    list_compras_by_cnpj,
    add_compra,
)

__all__ = [
    "ensure_compras_table",
    "list_compras_by_cnpj",
    "add_compra",
]

