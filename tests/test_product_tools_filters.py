import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.agent.tools import ProductTools


def _build_tools_without_init() -> ProductTools:
    return object.__new__(ProductTools)


def test_normalization_prefers_product_name_from_metadata():
    tools = _build_tools_without_init()
    raw = [
        {
            "id": 49,
            "table": "products",
            "description": "desc",
            "metadata": {
                "name": "Pardal 7",
                "title": "Titulo Invalido",
                "image_urls": [],
            },
        }
    ]

    out = tools._validate_and_normalize_results(raw)
    assert out and out[0]["name"] == "Pardal 7"


def test_filter_products_prefers_elastic_width_and_excludes_satin():
    tools = _build_tools_without_init()
    products = [
        {
            "id": 59,
            "name": "Cetim Carretel",
            "category": "Roupas",
            "technical_data": {
                "Linha": "Fitas de Cetim",
                "Largura nominal": "7mm",
                "Alongamento": "0 cm",
                "Composicao": "Poliester",
            },
        },
        {
            "id": 49,
            "name": "Pardal 7",
            "category": "Roupas",
            "technical_data": {
                "Linha": "Embutir",
                "Largura nominal": "7mm",
                "Alongamento": "24 a 26 cm",
                "Composicao": "Poliester / Elastodieno",
            },
        },
        {
            "id": 43,
            "name": "Juiz 7/8",
            "category": "Moda Intima",
            "technical_data": {
                "Linha": "Embutir",
                "Largura nominal": "8mm",
                "Alongamento": "26 a 27 cm",
                "Composicao": "Poliester / Elastodieno",
            },
        },
    ]

    out = tools._filter_products_by_query_constraints(
        query="quais sao os elasticos de 7mm para moda intima?",
        products=products,
    )

    ids = [p["id"] for p in out]
    assert 49 in ids
    assert 43 in ids
    assert 59 not in ids
    assert ids[0] == 49


def test_filter_products_does_not_force_elastic_when_query_is_ribbon():
    tools = _build_tools_without_init()
    products = [
        {
            "id": 59,
            "name": "Cetim Carretel",
            "category": "Roupas",
            "technical_data": {
                "Linha": "Fitas de Cetim",
                "Largura nominal": "7mm",
                "Alongamento": "0 cm",
            },
        },
        {
            "id": 49,
            "name": "Pardal 7",
            "category": "Roupas",
            "technical_data": {
                "Linha": "Embutir",
                "Largura nominal": "7mm",
                "Alongamento": "24 a 26 cm",
            },
        },
    ]

    out = tools._filter_products_by_query_constraints(
        query="preciso de fita de cetim 7mm",
        products=products,
    )
    ids = [p["id"] for p in out]
    assert 59 in ids


class _FakeRetriever:
    def __init__(self, rows):
        self._rows = rows

    def fetch_products_catalog(self, limit: int = 500):
        return self._rows[:limit]


def test_structured_search_matches_technical_fields_for_elastic_query():
    tools = _build_tools_without_init()
    tools.retriever = _FakeRetriever(
        [
            {
                "id": 49,
                "name": "Pardal 7",
                "category": "Roupas",
                "description_text": "Elastico de embutir para roupas.",
                "technical_data": {
                    "Linha": "Embutir",
                    "Largura nominal": "7mm",
                    "Composição": "Poliester / Elastodieno",
                    "Alongamento": "24 a 26 cm",
                    "Embalagem Carretel": "24x100=2400m",
                    "Embalagem Enfesto": "5000m",
                },
                "image_urls": [],
            },
            {
                "id": 43,
                "name": "Juiz 7/8",
                "category": "Moda Intima",
                "description_text": "Elastico de embutir para intimo.",
                "technical_data": {
                    "Linha": "Embutir",
                    "Largura nominal": "8mm",
                    "Composição": "Poliester / Elastodieno",
                    "Alongamento": "26 a 27 cm",
                    "Embalagem Carretel": "24x100=2400m",
                },
                "image_urls": [],
            },
            {
                "id": 59,
                "name": "Cetim Carretel",
                "category": "Roupas",
                "description_text": "Fita de cetim.",
                "technical_data": {
                    "Linha": "Fitas de Cetim",
                    "Largura nominal": "7mm",
                    "Composição": "Poliester",
                    "Alongamento": "0 cm",
                    "Embalagem Carretel": "10x100=1000m",
                },
                "image_urls": [],
            },
        ]
    )

    out = tools._search_products_by_technical_criteria(
        "quero elastico 7mm linha embutir composicao elastodieno embalagem carretel 2400m",
        limit=10,
    )
    ids = [item["id"] for item in out]
    assert ids
    assert ids[0] == 49
    assert 59 not in ids


def test_structured_search_finds_satin_by_line_and_packaging():
    tools = _build_tools_without_init()
    tools.retriever = _FakeRetriever(
        [
            {
                "id": 49,
                "name": "Pardal 7",
                "category": "Roupas",
                "description_text": "Elastico de embutir para roupas.",
                "technical_data": {
                    "Linha": "Embutir",
                    "Largura nominal": "7mm",
                    "Composição": "Poliester / Elastodieno",
                    "Alongamento": "24 a 26 cm",
                    "Embalagem Carretel": "24x100=2400m",
                },
                "image_urls": [],
            },
            {
                "id": 59,
                "name": "Cetim Carretel",
                "category": "Roupas",
                "description_text": "Fita de cetim.",
                "technical_data": {
                    "Linha": "Fitas de Cetim",
                    "Largura nominal": "7mm",
                    "Composição": "Poliester",
                    "Alongamento": "0 cm",
                    "Embalagem Carretel": "10x100=1000m",
                },
                "image_urls": [],
            },
        ]
    )

    out = tools._search_products_by_technical_criteria(
        "preciso de fita de cetim 7mm no carretel",
        limit=10,
    )
    ids = [item["id"] for item in out]
    assert ids
    assert ids[0] == 59
