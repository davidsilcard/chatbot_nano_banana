import asyncio

from src.agent.orchestration_graph import ConversationGraphOrchestrator


class _FakeAsyncNode:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def ainvoke(self, payload):
        self.calls.append(payload)
        if not self.outputs:
            return {}
        return self.outputs.pop(0)


def test_graph_orchestrator_retries_optimizer_and_routes_with_state():
    optimizer = _FakeAsyncNode(outputs=[{"optimized_query": ""}, {"optimized_query": "renda noiva"}])
    router = _FakeAsyncNode(outputs=[{"intermediate_steps": [("tool", [{"id": 1, "table": "products"}])]}])
    formatter = _FakeAsyncNode(outputs=[{"ok": True}])

    orchestrator = ConversationGraphOrchestrator(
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
    )

    out = asyncio.run(
        orchestrator.run(
            {
                "input": "quero renda para vestido de noiva",
                "session_id": "sess-graph-1",
                "chat_history": [],
            }
        )
    )

    assert out == {"ok": True}
    assert len(optimizer.calls) == 2  # retry aplicado
    assert router.calls and router.calls[0]["optimized_query"] == "renda noiva"
    assert orchestrator.last_trace == ["start", "optimize", "enrich_context", "route", "format", "end"]
