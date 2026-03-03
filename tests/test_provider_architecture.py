import ast
import os
import sys
from pathlib import Path

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.config.provider_policy import (
    ALLOWED_GEMINI_IMAGE_EDIT_MODELS,
    ALLOWED_OPENAI_CHAT_MODELS,
    ALLOWED_OPENAI_EMBEDDING_MODELS,
    POLICY,
    validate_runtime_provider_policy,
)


def _iter_google_imports(py_file: Path):
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("google"):
                    yield (node.lineno, f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.startswith("google"):
                yield (node.lineno, f"from {module} import ...")


def test_provider_policy_is_centralized_and_expected():
    assert POLICY.chat == "openai"
    assert POLICY.embeddings == "openai"
    assert POLICY.image_edit == "gemini"
    assert "gpt-4o" in ALLOWED_OPENAI_CHAT_MODELS
    assert "text-embedding-3-small" in ALLOWED_OPENAI_EMBEDDING_MODELS
    assert "gemini-2.5-flash-image-preview" in ALLOWED_GEMINI_IMAGE_EDIT_MODELS
    validate_runtime_provider_policy(
        openai_chat_model="gpt-4o",
        openai_chat_friendly_model="gpt-4o-mini",
        openai_embedding_model="text-embedding-3-small",
        gemini_image_edit_model="gemini-2.5-flash-image-preview",
    )


def test_google_imports_are_restricted_to_image_processor():
    repo_root = Path(__file__).resolve().parents[1]
    src_root = repo_root / "src"
    allowed = {(src_root / "vision" / "image_processor.py").resolve()}

    violations = []
    for py_file in src_root.rglob("*.py"):
        imports = list(_iter_google_imports(py_file))
        if not imports:
            continue
        if py_file.resolve() not in allowed:
            for lineno, stmt in imports:
                rel = py_file.resolve().relative_to(repo_root)
                violations.append(f"{rel}:{lineno}: {stmt}")

    assert not violations, "Google SDK fora de image_processor:\n" + "\n".join(violations)


def test_image_processor_uses_policy_model_only_for_edit():
    repo_root = Path(__file__).resolve().parents[1]
    image_processor = (repo_root / "src" / "vision" / "image_processor.py").read_text(encoding="utf-8")
    assert "self.image_edit_model = settings.GEMINI_IMAGE_EDIT_MODEL" in image_processor
    assert "model=self.image_edit_model" in image_processor
    # Bloqueia o uso de outro modelo Gemini nesse arquivo.
    assert 'model="gemini-2.5-flash"' not in image_processor


def test_runtime_modules_do_not_hardcode_model_literals():
    repo_root = Path(__file__).resolve().parents[1]
    targets = [
        repo_root / "src" / "agent" / "langchain_agent.py",
        repo_root / "src" / "rag" / "embedding_service.py",
        repo_root / "src" / "vision" / "image_processor.py",
        repo_root / "src" / "llm" / "llm_client.py",
        repo_root / "src" / "vision" / "vision_moderator.py",
    ]
    forbidden = [
        'model="gpt-4o"',
        'model="gpt-4o-mini"',
        'model="text-embedding-3-small"',
        'model="gemini-2.5-flash-image-preview"',
    ]
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        for marker in forbidden:
            assert marker not in text, f"Hardcode de modelo encontrado em {file_path}: {marker}"
