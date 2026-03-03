import asyncio
import json

import pytest

from src.agent.orchestration_graph import ConversationGraphOrchestrator


class _FakeAsyncNode:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def ainvoke(self, payload):
        self.calls.append(payload)
        if not self.outputs:
            return {}
        value = self.outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def _build_orchestrator(*, trace_export_path: str | None = None):
    optimizer = _FakeAsyncNode(outputs=[{"optimized_query": "renda noiva"}])
    router = _FakeAsyncNode(outputs=[{"intermediate_steps": [("tool", [{"id": 1, "table": "products"}])]}])
    formatter = _FakeAsyncNode(outputs=[{"introductory_sentence": "ok", "found_products": []}])
    return ConversationGraphOrchestrator(
        optimizer_chain=optimizer,
        router_executor=router,
        formatter_chain=formatter,
        extract_optimized_query=lambda out: out.get("optimized_query", ""),
        compute_intent_flags=lambda _q: {"comparative": False},
        resolve_selected_product=lambda _sid: {},
        log_optimizer_output=lambda x: x,
        log_router_output=lambda x: x,
        log_formatter_input=lambda x: x,
        max_optimize_retries=1,
        observability_enabled=True,
        trace_export_path=trace_export_path,
        trace_slow_threshold_ms=999999,
    )


def test_trace_summary_contains_expected_spans(tmp_path):
    trace_file = tmp_path / "traces.jsonl"
    orchestrator = _build_orchestrator(trace_export_path=str(trace_file))
    out = asyncio.run(orchestrator.run({"input": "quero renda", "session_id": "sess-eval-1", "chat_history": []}))
    assert out["introductory_sentence"] == "ok"

    summary = orchestrator.last_trace_summary
    assert summary["status"] == "ok"
    assert summary["trace_id"]
    span_names = [span["name"] for span in summary["spans"]]
    assert span_names == ["optimize", "enrich_context", "route", "format"]
    assert all((span["duration_ms"] or 0) >= 0 for span in summary["spans"])

    lines = trace_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    persisted = json.loads(lines[0])
    assert persisted["trace_id"] == summary["trace_id"]


def test_trace_summary_marks_error_when_formatter_fails():
    optimizer = _FakeAsyncNode(outputs=[{"optimized_query": "renda noiva"}])
    router = _FakeAsyncNode(outputs=[{"intermediate_steps": []}])
    formatter = _FakeAsyncNode(outputs=[RuntimeError("formatter-failed")])

    orchestrator = ConversationGraphOrchestrator(
        optimizer_chain=optimizer,
        router_executor=router,
        formatter_chain=formatter,
        extract_optimized_query=lambda out: out.get("optimized_query", ""),
        compute_intent_flags=lambda _q: {},
        resolve_selected_product=lambda _sid: {},
        log_optimizer_output=lambda x: x,
        log_router_output=lambda x: x,
        log_formatter_input=lambda x: x,
        observability_enabled=True,
        trace_slow_threshold_ms=999999,
    )

    with pytest.raises(RuntimeError, match="formatter-failed"):
        asyncio.run(orchestrator.run({"input": "x", "session_id": "sess-eval-2", "chat_history": []}))

    summary = orchestrator.last_trace_summary
    assert summary["status"] == "error"
    assert "formatter-failed" in (summary.get("error") or "")
    assert summary["spans"][-1]["name"] == "format"
    assert summary["spans"][-1]["status"] == "error"
