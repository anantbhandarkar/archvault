"""Build and run the ADK review agent against the ArchVault MCP server (stdio subprocess)."""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.genai import types
from mcp.client.stdio import StdioServerParameters

from .. import telemetry
from ..store import Store
from .gate import ALLOWED_TOOLS, GATED_TOOLS, ApprovalGate, DenyAll
from .output import validate_review
from .prompts import EXECUTOR, PLANNER

DEFAULT_MODEL = os.environ.get("ARCHVAULT_MODEL", "ollama_chat/qwen3:8b")
# USD per 1M tokens (input, output). Local Ollama runs cost nothing.
PRICES = {"ollama_chat/": (0.0, 0.0), "ollama/": (0.0, 0.0), "scripted/": (0.0, 0.0)}


def price_for(model_name: str) -> tuple[float, float] | None:
    for prefix, p in PRICES.items():
        if model_name.startswith(prefix):
            return p
    return None


def make_model(name: str) -> BaseLlm:
    if name.startswith("scripted/"):
        from .scripted import ScriptedReviewLlm
        return ScriptedReviewLlm(model=name)
    if price_for(name) is None and os.environ.get("ARCHVAULT_ALLOW_PAID") != "yes":
        raise RuntimeError(f"model {name} is not a local model. Set ARCHVAULT_ALLOW_PAID=yes only after the owner says yes.")
    from google.adk.models.lite_llm import LiteLlm
    return LiteLlm(model=name)


@dataclass
class ToolCall:
    name: str
    args: dict
    outcome: str = "pending"  # ok | error | blocked_gate | blocked_policy


@dataclass
class ReviewResult:
    task: str
    model: str
    prompt_version: str
    text: str = ""
    answer: dict | None = None
    errors: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    retrieved: list[str] = field(default_factory=list)
    gate_decisions: list[dict] = field(default_factory=list)
    plan: str = ""
    latency_s: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float | None = 0.0
    retried: bool = False
    trace_id: str = ""

    @property
    def valid(self) -> bool:
        return self.answer is not None and not self.errors

    def to_dict(self) -> dict:
        d = asdict(self)
        d["valid"] = self.valid
        return d


def _texts(resp: Any) -> list[str]:
    """Pull text blocks out of an MCP tool response as ADK hands it to callbacks."""
    if isinstance(resp, dict):
        out = []
        for c in resp.get("content", []) or []:
            if isinstance(c, dict) and c.get("text"):
                out.append(c["text"])
        if not out and "result" in resp:
            out.append(str(resp["result"]))
        return out
    return [str(resp)]


def _citations_from(tool: str, payload: dict) -> set[str]:
    got: set[str] = set()
    if payload.get("cite_as"):
        got.add(payload["cite_as"])
    for rc in payload.get("rule_citations", []) or []:
        got.add(rc)
    for p in payload.get("patterns", []) or []:
        got.add(f"{p['artifact_id']}@{p['version']}")
    for link in payload.get("links", []) or []:
        if link.get("dst_version"):
            got.add(f"{link['dst_id']}@{link['dst_version']}")
    if tool == "propose_change" and payload.get("version"):
        got.add(f"{payload['artifact_id']}@{payload['version']}")
    return got


class _Recorder:
    def __init__(self, result: ReviewResult, gate: ApprovalGate):
        self.r, self.gate = result, gate

    def before_tool(self, tool, args, tool_context):
        call = ToolCall(tool.name, dict(args))
        self.r.tool_calls.append(call)
        if tool.name not in ALLOWED_TOOLS:
            call.outcome = "blocked_policy"
            return {"error": f"tool {tool.name} is not allowed for the review agent"}
        if tool.name in GATED_TOOLS:
            ok, why = self.gate.decide(tool.name, dict(args))
            self.r.gate_decisions.append({"tool": tool.name, "approved": ok, "reason": why})
            if not ok:
                call.outcome = "blocked_gate"
                return {"status": "not_sent", "reason": f"human approval gate: {why}. Report the fix as a suggestion only."}
        return None

    def after_tool(self, tool, args, tool_context, tool_response):
        call = next((c for c in reversed(self.r.tool_calls) if c.name == tool.name and c.outcome == "pending"), None)
        is_err = isinstance(tool_response, dict) and (tool_response.get("isError") or tool_response.get("is_error") or "error" in tool_response)
        if call:
            call.outcome = "error" if is_err else "ok"
        if not is_err:
            for t in _texts(tool_response):
                try:
                    payload = json.loads(t)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(payload, dict):
                    for c in _citations_from(tool.name, payload):
                        if c not in self.r.retrieved:
                            self.r.retrieved.append(c)
        return None


def build_agent(model: BaseLlm, toolset: McpToolset, recorder: _Recorder, prompt_version: str) -> SequentialAgent:
    planner = LlmAgent(name="planner", model=model, instruction=PLANNER[prompt_version], output_key="plan",
                       include_contents="default")
    executor = LlmAgent(
        name="executor", model=model,
        instruction=lambda ctx: EXECUTOR[prompt_version].replace("<<PLAN>>", str(ctx.state.get("plan", ""))),
        tools=[toolset], before_tool_callback=recorder.before_tool, after_tool_callback=recorder.after_tool)
    return SequentialAgent(name="architecture_review", sub_agents=[planner, executor])


def make_toolset(db_path: str, token: str, trace_file: str | None) -> McpToolset:
    env = {"ARCHVAULT_DB": db_path, "ARCHVAULT_TOKEN": token, "PYTHONPATH": os.pathsep.join(sys.path)}
    if trace_file:
        env["ARCHVAULT_TRACE_FILE"] = trace_file
    params = StdioServerParameters(command=sys.executable, args=["-m", "archvault.mcp_server"], env=env)
    return McpToolset(connection_params=StdioConnectionParams(server_params=params, timeout=30),
                      tool_filter=sorted(ALLOWED_TOOLS))


async def run_review(task: str, *, db_path: str, token: str, model_name: str = DEFAULT_MODEL,
                     prompt_version: str = "review-v1", gate: ApprovalGate | None = None,
                     trace_file: str | None = None, max_repairs: int = 1) -> ReviewResult:
    tracer = telemetry.setup("archvault-agent", trace_file)
    store = Store(db_path)
    principal = store.resolve_token(token)
    if principal is None:
        raise PermissionError("invalid token")
    result = ReviewResult(task=task, model=model_name, prompt_version=prompt_version)
    recorder = _Recorder(result, gate or DenyAll())
    model = make_model(model_name)
    toolset = make_toolset(db_path, token, trace_file)
    t0 = time.perf_counter()
    with tracer.start_as_current_span("agent.review") as span:
        span.set_attribute("gen_ai.request.model", model_name)
        span.set_attribute("archvault.prompt_version", prompt_version)
        result.trace_id = format(span.get_span_context().trace_id, "032x")
        try:
            agent = build_agent(model, toolset, recorder, prompt_version)
            sessions = InMemorySessionService()
            runner = Runner(agent=agent, app_name="archvault", session_service=sessions)
            sess = await sessions.create_session(app_name="archvault", user_id="reviewer", session_id=uuid.uuid4().hex)
            message = task
            for attempt in range(max_repairs + 1):
                with tracer.start_as_current_span("agent.attempt") as aspan:
                    aspan.set_attribute("archvault.attempt", attempt)
                    final = ""
                    async for ev in runner.run_async(user_id="reviewer", session_id=sess.id,
                                                     new_message=types.Content(role="user", parts=[types.Part(text=message)])):
                        if ev.usage_metadata:
                            result.tokens_in += ev.usage_metadata.prompt_token_count or 0
                            result.tokens_out += ev.usage_metadata.candidates_token_count or 0
                        if ev.author == "executor" and ev.content and ev.content.parts:
                            t = "".join(p.text or "" for p in ev.content.parts if p.text and not getattr(p, "thought", False))
                            if t.strip():
                                final = t
                    s = await sessions.get_session(app_name="archvault", user_id="reviewer", session_id=sess.id)
                    result.plan = str(s.state.get("plan", ""))[:2000]
                    result.text = final
                    result.answer, result.errors = validate_review(final, store, principal, set(result.retrieved))
                    aspan.set_attribute("archvault.valid", not result.errors)
                if not result.errors or attempt == max_repairs:
                    break
                result.retried = True
                message = ("Your last answer failed validation: " + "; ".join(result.errors[:5]) +
                           ". Return only the corrected JSON object. Cite only artifact ids and versions that a tool returned.")
        finally:
            await toolset.close()
            result.latency_s = round(time.perf_counter() - t0, 3)
            p = price_for(model_name)
            result.cost_usd = round((result.tokens_in * p[0] + result.tokens_out * p[1]) / 1e6, 6) if p else None
            span.set_attribute("archvault.valid", result.valid)
            span.set_attribute("gen_ai.usage.input_tokens", result.tokens_in)
            span.set_attribute("gen_ai.usage.output_tokens", result.tokens_out)
            store.audit(principal, "agent.review", task[:120], "ok" if result.valid else "invalid_output",
                        {"model": model_name, "prompt_version": prompt_version, "errors": result.errors[:5],
                         "tools": [c.name for c in result.tool_calls], "gate": result.gate_decisions})
    return result
