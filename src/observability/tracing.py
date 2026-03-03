from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional
import json
import uuid

from src.utils.logger import get_logger

logger = get_logger(__name__)


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class TraceSpan:
    name: str
    started_at: str
    start_perf: float
    status: str = "running"
    finished_at: Optional[str] = None
    duration_ms: Optional[float] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
            "status": self.status,
            "error": self.error,
            "metadata": self.metadata,
        }


class TraceCollector:
    """
    Coletor simples de tracing por execução.
    Guarda spans por nó do grafo e gera um resumo serializável em dict/JSON.
    """

    def __init__(self, *, session_id: str, input_text: str):
        self.trace_id = str(uuid.uuid4())
        self.session_id = session_id
        self.input_text = input_text
        self.started_at = _utc_iso_now()
        self._start_perf = perf_counter()
        self.spans: List[TraceSpan] = []

    def start_span(self, name: str, *, metadata: Optional[Dict[str, Any]] = None) -> int:
        span = TraceSpan(
            name=name,
            started_at=_utc_iso_now(),
            start_perf=perf_counter(),
            metadata=dict(metadata or {}),
        )
        self.spans.append(span)
        return len(self.spans) - 1

    def end_span(
        self,
        index: int,
        *,
        status: str = "ok",
        error: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if index < 0 or index >= len(self.spans):
            return
        span = self.spans[index]
        duration = (perf_counter() - span.start_perf) * 1000
        span.duration_ms = round(duration, 2)
        span.finished_at = _utc_iso_now()
        span.status = status
        span.error = error
        if metadata:
            span.metadata.update(metadata)

    def finalize(
        self,
        *,
        status: str = "ok",
        error: Optional[str] = None,
        retries: Optional[Dict[str, int]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        total_ms = round((perf_counter() - self._start_perf) * 1000, 2)
        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "finished_at": _utc_iso_now(),
            "total_duration_ms": total_ms,
            "status": status,
            "error": error,
            "input_len": len(self.input_text or ""),
            "retries": dict(retries or {}),
            "spans": [s.to_dict() for s in self.spans],
            "metadata": dict(metadata or {}),
        }


def export_trace_jsonl(trace_summary: Dict[str, Any], output_path: str) -> None:
    try:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as f:
            f.write(json.dumps(trace_summary, ensure_ascii=True) + "\n")
    except Exception as e:
        logger.warning("Falha ao exportar trace para JSONL (%s): %s", output_path, e)
