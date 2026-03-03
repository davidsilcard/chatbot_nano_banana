import json
import os
import sys

import pytest

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
sys.path.insert(0, project_root)

from src.agent.langchain_agent import LangChainAgent
from src.agent.output_schemas import ExtendedAgentAnswer


class _LegacyToolCallResponse:
    def __init__(self, payload: dict):
        self.additional_kwargs = {
            "tool_calls": [
                {
                    "type": "function",
                    "function": {"name": "final_answer", "arguments": json.dumps(payload)},
                }
            ]
        }


@pytest.mark.parametrize(
    "query,expected",
    [
        ("qual a diferença entre Jaraguá e Savana?", True),
        ("me mostre rendas para vestido de noiva", False),
        ("vamos comparar elástico vs renda", True),
    ],
)
def test_eval_intent_flag_comparative(query, expected):
    agent = object.__new__(LangChainAgent)
    out = agent._compute_intent_flags(query)
    assert out["comparative"] is expected


def test_eval_formatter_accepts_structured_output_and_legacy_fallback():
    agent = object.__new__(LangChainAgent)
    agent.formatter_schema = ExtendedAgentAnswer

    structured = {
        "introductory_sentence": "Resposta estruturada",
        "found_products": [],
        "blog_posts": [],
    }
    structured_answer = agent._coerce_formatter_answer(structured)
    assert structured_answer.introductory_sentence == "Resposta estruturada"

    legacy = _LegacyToolCallResponse(
        {
            "introductory_sentence": "Resposta legada",
            "found_products": [],
            "blog_posts": [],
        }
    )
    legacy_answer = agent._coerce_formatter_answer(legacy)
    assert legacy_answer.introductory_sentence == "Resposta legada"
