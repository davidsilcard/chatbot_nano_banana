import os
import sys
import pytest

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.rag.hybrid_search import HybridSearch


@pytest.fixture(autouse=True)
def _disable_embedding_network(monkeypatch):
    # Garante comportamento determinístico e offline para estes testes.
    monkeypatch.setattr("src.rag.embedding_service.generate_embedding", lambda _query: None)


class _FakeRetriever:
    def vector_search(self, *args, **kwargs):  # not used when embedding is None
        return []

    def keyword_search(self, query: str, table_name: str, limit: int = 5):
        # Deterministic keyword results that include duplicates across tables
        if table_name == "products":
            return [
                {"id": 1, "table": "products", "description": "p-desc-1", "metadata": {"title": "P1"}},
                {"id": 2, "table": "products", "description": "p-desc-2", "metadata": {"title": "P2"}},
            ][:limit]
        if table_name == "blog_posts":
            return [
                {"id": 1, "table": "blog_posts", "description": "b-desc-1", "metadata": {"title": "B1"}},
                {"id": 3, "table": "blog_posts", "description": "b-desc-3", "metadata": {"title": "B3"}},
            ][:limit]
        return []


def _build_hybrid_with_fake_retriever():
    # Bypasses __init__ (which touches DB) and injects a fake retriever
    hs = object.__new__(HybridSearch)
    hs.retriever = _FakeRetriever()
    return hs


def test_hybrid_search_combines_and_deduplicates():
    hs = _build_hybrid_with_fake_retriever()
    # embedding generation returns None → vector branch empty; keyword results used
    results = HybridSearch.search(hs, query="any", top_k=5)
    # Should combine both tables and deduplicate by (table,id)
    # Expect 4 unique results (2 products + 2 blog posts)
    assert isinstance(results, list)
    assert len(results) == 4
    # Keep table markers
    tables = {r["table"] for r in results}
    assert "products" in tables and "blog_posts" in tables


def test_hybrid_search_respects_table_filter():
    hs = _build_hybrid_with_fake_retriever()
    results = HybridSearch.search(hs, query="any", top_k=5, table_filter="products")
    assert all(r["table"] == "products" for r in results)
    assert len(results) == 2
