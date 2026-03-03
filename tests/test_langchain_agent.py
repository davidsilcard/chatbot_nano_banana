import asyncio
import json
import os
import sys
import pytest

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.agent.langchain_agent import LangChainAgent
from src.agent.output_schemas import ExtendedAgentAnswer


class _FakeLLMResponse:
    def __init__(self, payload: dict) -> None:
        # Simula a estrutura esperada por process_query (tool_calls de final_answer)
        args_json = json.dumps(payload)
        self.additional_kwargs = {
            "tool_calls": [
                {
                    "type": "function",
                    "function": {"name": "final_answer", "arguments": args_json},
                }
            ]
        }


class _FakeChain:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    async def ainvoke(self, _):
        return _FakeLLMResponse(self.payload)


class _FakeChainRaw:
    def __init__(self, payload) -> None:
        self.payload = payload

    async def ainvoke(self, _):
        return self.payload


def test_langchain_agent_process_query_with_fake_chain():
    # Instancia sem chamar __init__ para evitar dependências externas
    agent = object.__new__(LangChainAgent)
    # Define o schema esperado para validação
    agent.formatter_schema = ExtendedAgentAnswer
    # Injeta uma main_chain fake que retorna tool_calls de final_answer
    agent.main_chain = _FakeChain(
        payload={
            "introductory_sentence": "Encontrei estes produtos para você:",
            "found_products": [
                {"id": 101, "name": "Elástico X", "description": "Para cós", "image_urls": [], "table": "products"}
            ],
        }
    )

    # Também precisamos que o agent tenha uma instância de ferramentas com close()
    class _DummyTools:
        def close(self):
            pass

    agent.product_tools_instance = _DummyTools()

    out = asyncio.run(agent.process_query("preciso de elástico para cueca", session_id="sess-t1"))
    assert "text" in out and "products" in out
    assert "Encontrei estes produtos" in out["text"]
    assert isinstance(out["products"], list) and out["products"][0]["id"] == 101


def test_langchain_agent_process_query_with_structured_output_dict():
    # Instancia sem __init__ para evitar chamadas externas
    agent = object.__new__(LangChainAgent)
    agent.formatter_schema = ExtendedAgentAnswer
    agent.main_chain = _FakeChainRaw(
        {
            "introductory_sentence": "Resposta estruturada direta",
            "found_products": [],
            "blog_posts": [],
            "suggested_questions": ["Quer ver outra cor?"],
        }
    )

    class _DummyTools:
        def close(self):
            pass

    agent.product_tools_instance = _DummyTools()

    out = asyncio.run(agent.process_query("teste structured", session_id="sess-structured"))
    assert out["text"] == "Resposta estruturada direta"
    assert out.get("suggested_questions") == ["Quer ver outra cor?"]


def test_extract_optimized_query_accepts_structured_dict():
    agent = object.__new__(LangChainAgent)
    agent.last_optimized_query = ""
    q = agent._extract_optimized_query({"optimized_query": "renda noiva"})
    assert q == "renda noiva"
    assert agent.last_optimized_query == "renda noiva"



def test_langchain_agent_uses_precomputed_blog_relations():
    agent = object.__new__(LangChainAgent)
    agent.formatter_schema = ExtendedAgentAnswer
    agent.main_chain = _FakeChain(
        payload={
            "introductory_sentence": "Aqui estão alguns conteúdos úteis:",
            "found_products": [],
            "blog_posts": [
                {"id": 7, "title": "Inspiração Noiva", "summary": "Resumo do post", "url": "https://exemplo.com/artigo"}
            ],
        }
    )

    class _FakeRetriever:
        def get_related_products_for_blog(self, blog_post_id, limit=4):
            assert blog_post_id == 7
            return [{"id": 501, "name": "Renda Doce", "description_text": "Detalhes", "image_urls": ["https://img"]}]

        def get_by_id(self, table, record_id):
            return {"content_text": "conteudo"}

    class _FakeHybrid:
        def search(self, **kwargs):
            return []

    class _FakeTools:
        def __init__(self):
            self.retriever = _FakeRetriever()
            self.hybrid_search = _FakeHybrid()

        def _validate_and_normalize_results(self, raw):
            normalized = []
            for item in raw:
                m = item.get("metadata", {})
                normalized.append({"id": m.get("id"), "name": m.get("name"), "image_urls": m.get("image_urls", [])})
            return normalized

        def close(self):
            pass

    agent.product_tools_instance = _FakeTools()

    out = asyncio.run(agent.process_query("inspiração noiva", session_id="sess-blog"))
    assert "blog_posts" in out
    assert len(out["blog_posts"]) == 1
    related = out["blog_posts"][0]["related_products"]
    assert related and related[0]["id"] == 501
