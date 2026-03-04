from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List
from collections.abc import Mapping

from src.observability.tracing import TraceCollector, export_trace_jsonl
from src.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class AgentGraphState:
    input: str
    session_id: str
    chat_history: List[Any]
    optimized_query_obj: Any = None
    optimized_query: str = ""
    intent_flags: Dict[str, Any] = field(default_factory=dict)
    selected_product: Dict[str, Any] = field(default_factory=dict)
    tool_results: Dict[str, Any] = field(default_factory=dict)
    raw_tool_output: List[Any] = field(default_factory=list)
    retries: Dict[str, int] = field(default_factory=lambda: {"optimize": 0})
    trace: List[str] = field(default_factory=list)
    trace_collector: TraceCollector | None = None
    trace_id: str = ""


class ConversationGraphOrchestrator:
    """
    Orquestrador stateful em formato de grafo para o fluxo:
    START -> optimize -> enrich_context -> route -> format -> END
    """

    def __init__(
        self,
        *,
        optimizer_chain: Any,
        router_executor: Any,
        formatter_chain: Any,
        extract_optimized_query: Callable[[Any], str],
        compute_intent_flags: Callable[[Any], Dict[str, Any]],
        resolve_selected_product: Callable[[Any], Dict[str, Any]],
        log_optimizer_output: Callable[[Any], Any],
        log_router_output: Callable[[Any], Any],
        log_formatter_input: Callable[[Dict[str, Any]], Dict[str, Any]],
        max_optimize_retries: int = 1,
        observability_enabled: bool = True,
        trace_export_path: str | None = None,
        trace_slow_threshold_ms: int = 2500,
    ) -> None:
        self.optimizer_chain = optimizer_chain
        self.router_executor = router_executor
        self.formatter_chain = formatter_chain
        self.extract_optimized_query = extract_optimized_query
        self.compute_intent_flags = compute_intent_flags
        self.resolve_selected_product = resolve_selected_product
        self.log_optimizer_output = log_optimizer_output
        self.log_router_output = log_router_output
        self.log_formatter_input = log_formatter_input
        self.max_optimize_retries = max_optimize_retries
        self.observability_enabled = observability_enabled
        self.trace_export_path = trace_export_path
        self.trace_slow_threshold_ms = trace_slow_threshold_ms
        self.last_trace: List[str] = []
        self.last_trace_summary: Dict[str, Any] = {}

    async def run(self, payload: Dict[str, Any]) -> Any:
        state = AgentGraphState(
            input=str(payload.get("input") or ""),
            session_id=str(payload.get("session_id") or ""),
            chat_history=list(payload.get("chat_history") or []),
        )
        if self.observability_enabled:
            state.trace_collector = TraceCollector(session_id=state.session_id, input_text=state.input)
            state.trace_id = state.trace_collector.trace_id
        state.trace.append("start")

        try:
            await self._optimize_query(state)
            self._enrich_context(state)
            await self._route_tools(state)
            response = await self._format_response(state)
        except Exception as e:
            self._finalize_trace(state=state, status="error", error=str(e))
            raise

        state.trace.append("end")
        self.last_trace = list(state.trace)
        self._finalize_trace(state=state, status="ok", error=None)
        return response

    async def _optimize_query(self, state: AgentGraphState) -> None:
        span = self._start_span(state, "optimize")
        state.trace.append("optimize")
        attempts = self.max_optimize_retries + 1
        used_fallback = False
        found_optimized_query = False
        try:
            for attempt in range(attempts):
                optimizer_output = await self.optimizer_chain.ainvoke({"input": state.input})
                state.optimized_query_obj = self.log_optimizer_output(optimizer_output)
                optimized_query = (self.extract_optimized_query(state.optimized_query_obj) or "").strip()
                if optimized_query:
                    state.optimized_query = optimized_query
                    found_optimized_query = True
                    break
                if attempt < attempts - 1:
                    state.retries["optimize"] += 1

            if not found_optimized_query:
                # Fallback defensivo para evitar quebrar o fluxo quando o otimizador não retornar tool_call.
                state.optimized_query = state.input
                used_fallback = True
                logger.warning("Optimizer vazio após retries; usando query original como fallback.")
        except Exception as e:
            self._end_span(state, span, status="error", error=str(e), metadata={"attempts": attempts})
            raise
        self._end_span(
            state,
            span,
            status="ok",
            metadata={
                "attempts": attempts,
                "used_fallback_query": used_fallback,
                "optimized_query_len": len(state.optimized_query or ""),
            },
        )

    def _enrich_context(self, state: AgentGraphState) -> None:
        span = self._start_span(state, "enrich_context")
        state.trace.append("enrich_context")
        state.intent_flags = self.compute_intent_flags(state.input)
        state.selected_product = self.resolve_selected_product(state.session_id) or {}
        self._end_span(
            state,
            span,
            metadata={
                "has_selected_product": bool(state.selected_product),
                "intent_flags": dict(state.intent_flags or {}),
            },
        )

    async def _route_tools(self, state: AgentGraphState) -> None:
        span = self._start_span(state, "route")
        state.trace.append("route")

        scoped_to_selected = False
        effective_optimized_query = state.optimized_query
        try:
            selected = state.selected_product if isinstance(state.selected_product, dict) else {}
            selected_name = str(selected.get("name") or selected.get("title") or "").strip()
            has_selected = bool(selected_name)
            is_measure_followup = bool((state.intent_flags or {}).get("measure_followup"))
            is_comparative = bool((state.intent_flags or {}).get("comparative"))
            normalized_optimized = (effective_optimized_query or "").lower()
            needs_scope = has_selected and is_measure_followup and not is_comparative
            if needs_scope and selected_name.lower() not in normalized_optimized:
                base_query = effective_optimized_query or state.input or ""
                effective_optimized_query = f"{selected_name} {base_query}".strip()
                state.optimized_query = effective_optimized_query
                scoped_to_selected = True
        except Exception:
            scoped_to_selected = False

        router_input = {
            "input": state.input,
            "optimized_query": effective_optimized_query,
            "chat_history": state.chat_history,
            "session_id": state.session_id,
            "intent_flags": state.intent_flags,
            "selected_product": state.selected_product,
        }
        try:
            router_output = await self.router_executor.ainvoke(router_input)
            state.tool_results = self.log_router_output(router_output)
            state.raw_tool_output = [step[1] for step in state.tool_results.get("intermediate_steps", [])]
            self._end_span(
                state,
                span,
                metadata={
                    "intermediate_steps": len(state.tool_results.get("intermediate_steps", []) or []),
                    "scoped_to_selected_product": scoped_to_selected,
                },
            )
        except Exception as e:
            logger.warning("Falha no nó de roteamento; seguindo com resultados vazios. erro=%s", e)
            state.tool_results = {"intermediate_steps": []}
            state.raw_tool_output = []
            self._end_span(state, span, status="error", error=str(e), metadata={"intermediate_steps": 0})

    async def _format_response(self, state: AgentGraphState) -> Any:
        span = self._start_span(state, "format")
        state.trace.append("format")
        formatter_input = {
            "input": state.input,
            "optimized_query_obj": state.optimized_query_obj,
            "optimized_query": state.optimized_query,
            "chat_history": state.chat_history,
            "session_id": state.session_id,
            "intent_flags": state.intent_flags,
            "selected_product": state.selected_product,
            "tool_results": state.tool_results,
            "raw_tool_output": state.raw_tool_output,
        }
        prepared = self.log_formatter_input(formatter_input)
        try:
            response = await self.formatter_chain.ainvoke(prepared)
            self._end_span(state, span, metadata={"response_type": type(response).__name__})
            return response
        except Exception as e:
            self._end_span(state, span, status="error", error=str(e))
            raise

    def _start_span(self, state: AgentGraphState, name: str) -> int:
        if not state.trace_collector:
            return -1
        return state.trace_collector.start_span(name)

    def _end_span(
        self,
        state: AgentGraphState,
        span_index: int,
        *,
        status: str = "ok",
        error: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        if not state.trace_collector:
            return
        state.trace_collector.end_span(
            span_index,
            status=status,
            error=error,
            metadata=dict(metadata or {}),
        )

    def _finalize_trace(self, *, state: AgentGraphState, status: str, error: str | None) -> None:
        if not state.trace_collector:
            self.last_trace_summary = {}
            return
        summary = state.trace_collector.finalize(
            status=status,
            error=error,
            retries=state.retries,
            metadata={"graph_trace": list(state.trace)},
        )
        self.last_trace_summary = summary
        total_ms = float(summary.get("total_duration_ms") or 0.0)
        logger.info(
            "[TRACE] trace_id=%s session_id=%s status=%s total_ms=%.2f retries=%s",
            summary.get("trace_id"),
            summary.get("session_id"),
            summary.get("status"),
            total_ms,
            summary.get("retries"),
        )
        if total_ms >= float(self.trace_slow_threshold_ms):
            logger.warning(
                "[TRACE] execução lenta detectada trace_id=%s total_ms=%.2f threshold_ms=%s",
                summary.get("trace_id"),
                total_ms,
                self.trace_slow_threshold_ms,
            )
        if self.trace_export_path:
            export_trace_jsonl(summary, self.trace_export_path)


class GraphChainAdapter:
    """Adapter simples para manter a assinatura `ainvoke(payload)` usada pelo agente."""

    def __init__(self, orchestrator: ConversationGraphOrchestrator):
        self.orchestrator = orchestrator

    async def ainvoke(self, payload: Dict[str, Any]) -> Any:
        return await self.orchestrator.run(payload)
