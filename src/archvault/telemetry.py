"""OpenTelemetry setup for ArchVault: proposalgate.telemetry with ArchVault's env var and tracer name.

The MCP server runs as its own process, so it writes to the same file. Each line holds
the trace id, so one review run can be joined across both processes.
"""

from __future__ import annotations

from opentelemetry import trace
from proposalgate.telemetry import JsonlSpanExporter, read_spans
from proposalgate.telemetry import setup as _setup

__all__ = ["JsonlSpanExporter", "read_spans", "setup"]


def setup(service: str, path: str | None = None) -> trace.Tracer:
    """Configure a global tracer provider once per process. Path comes from ARCHVAULT_TRACE_FILE."""
    return _setup(service, path, env_var="ARCHVAULT_TRACE_FILE", tracer_name="archvault")
