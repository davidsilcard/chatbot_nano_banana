"""Funções utilitárias para consultas simples na tabela de produtos."""

from .actions import list_categories, list_products_by_category, get_product_by_id

__all__ = ["list_categories", "list_products_by_category", "get_product_by_id"]
