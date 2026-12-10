"""OpenTelemetry setup: agent and tool spans go to a JSONL file (one span per line).

An MCP server runs as its own process, so it writes to the same file. Each line holds
the trace id, so one agent run can be joined across both processes.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Sequence

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

_lock = threading.Lock()
_configured: dict[str, TracerProvider] = {}


class JsonlSpanExporter(SpanExporter):
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with _lock, open(self.path, "a") as f:
            for s in spans:
                ctx = s.get_span_context()
                f.write(json.dumps({
                    "name": s.name,
                    "service": s.resource.attributes.get("service.name"),
                    "trace_id": format(ctx.trace_id, "032x"),
                    "span_id": format(ctx.span_id, "016x"),
                    "parent_id": format(s.parent.span_id, "016x") if s.parent else None,
                    "start_ns": s.start_time, "end_ns": s.end_time,
                    "duration_ms": round((s.end_time - s.start_time) / 1e6, 2) if s.end_time else None,
                    "status": s.status.status_code.name,
                    "attributes": {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in (s.attributes or {}).items()},
                }) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:  # pragma: no cover
        pass


def setup(service: str, path: str | None = None, env_var: str = "PROPOSALGATE_TRACE_FILE",
          tracer_name: str = "proposalgate") -> trace.Tracer:
    """Configure a global tracer provider once per process. Path comes from the argument or env_var."""
    path = path or os.environ.get(env_var)
    if path and service not in _configured:
        provider = TracerProvider(resource=Resource.create({"service.name": service}))
        provider.add_span_processor(SimpleSpanProcessor(JsonlSpanExporter(path)))
        try:
            trace.set_tracer_provider(provider)
        except Exception:  # a provider already exists; add ours as a processor source
            pass
        _configured[service] = provider
        return provider.get_tracer(tracer_name)
    if service in _configured:
        return _configured[service].get_tracer(tracer_name)
    return trace.get_tracer(tracer_name)


def read_spans(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]
