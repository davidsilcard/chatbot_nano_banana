import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from scripts import build_blog_product_relations as mod


def test_build_relations_with_limit(monkeypatch):
    captured = {}

    def fake_fetch(limit=None):
        captured["limit"] = limit
        return [{"id": 1, "title": "Post", "content_text": "texto exemplo"}]

    class FakeHybrid:
        def __init__(self):
            self.calls = []

        def search(self, query: str, top_k: int, alpha: float, table_filter: str):
            captured["search"] = {
                "query": query,
                "top_k": top_k,
                "alpha": alpha,
                "table": table_filter,
            }
            return [{"id": 2, "table": "products"}]

    def fake_upsert(blog_post_id, products):
        captured["upsert"] = (blog_post_id, len(products))
        return len(products)

    monkeypatch.setattr(mod, "fetch_blog_posts", fake_fetch)
    monkeypatch.setattr(mod, "HybridSearch", FakeHybrid)
    monkeypatch.setattr(mod, "upsert_relations", fake_upsert)

    mod.main(top_k=3, alpha=0.7, limit_posts=5)

    assert captured["limit"] == 5
    assert captured["search"]["top_k"] == 3
    assert captured["search"]["alpha"] == 0.7
    assert captured["search"]["table"] == "products"
    assert captured["upsert"] == (1, 1)
