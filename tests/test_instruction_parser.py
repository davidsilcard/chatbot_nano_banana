import os
import sys

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.vision.instruction_parser import parse_instruction


def test_parse_instruction_extracts_object_and_builds_prompt():
    obj, prompt = parse_instruction("troque a cor da lingerie para vermelho")
    assert obj == "lingerie"
    assert "lingerie" in prompt
    assert "Analise a imagem" in prompt


def test_parse_instruction_handles_do():
    obj, prompt = parse_instruction("troque a cor do casaco para azul")
    assert obj == "casaco"
    assert "casaco" in prompt
