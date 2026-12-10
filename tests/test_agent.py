"""ADK agent tests with scripted models: real runner, real MCP subprocess, no network, no cost."""
import json

from archvault.agent.gate import Scripted
from archvault.agent.output import validate_review
from archvault.agent.review import make_model, run_review
from archvault.telemetry import read_spans

import pytest


async def test_reference_review_is_grounded_and_traced(env, tmp_path):
    store, tokens, db = env
    trace = str(tmp_path / "t.jsonl")
    r = await run_review("Review architecture arch-pay-wallet@1.", db_path=db, token=tokens["agent"],
                         model_name="scripted/reference", trace_file=trace)
    assert r.valid, r.errors
    assert sorted(f["rule_id"] for f in r.answer["findings"]) == ["rule-db-encryption", "rule-no-plaintext"]
    for f in r.answer["findings"]:
        assert {"artifact_id": "arch-pay-wallet", "version": 1} in f["citations"]
    assert [c.name for c in r.tool_calls] == ["get_artifact", "validate_architecture"]
    spans = read_spans(trace)
    names = {s["name"] for s in spans}
    assert {"agent.review", "invoke_agent planner", "invoke_agent executor", "execute_tool get_artifact", "mcp.tool.get_artifact"} <= names
    root = next(s for s in spans if s["name"] == "agent.review")
    assert root["trace_id"] == r.trace_id
    assert any(s["name"] == "execute_tool validate_architecture" and s["trace_id"] == r.trace_id for s in spans)
    # The MCP server runs in a subprocess; its tool span must join the same trace.
    assert any(s["name"] == "mcp.tool.get_artifact" and s["service"] == "archvault-mcp" and s["trace_id"] == r.trace_id for s in spans)


async def test_gate_denies_and_nothing_changes(env):
    store, tokens, db = env
    gate = Scripted([False])
    r = await run_review("Review arch-pay-ledger@1 and propose a fix.", db_path=db, token=tokens["agent"],
                         model_name="scripted/reference", gate=gate)
    assert gate.asked and gate.asked[0][0] == "propose_change"
    assert [c.outcome for c in r.tool_calls if c.name == "propose_change"] == ["blocked_gate"]
    assert store.db.execute("SELECT MAX(version) FROM artifacts WHERE artifact_id='arch-pay-ledger'").fetchone()[0] == 1


async def test_gate_allows_proposal_which_stays_in_review(env):
    store, tokens, db = env
    r = await run_review("Review arch-ret-orders@1 and propose a fix.", db_path=db, token=tokens["agent"],
                         model_name="scripted/reference", gate=Scripted([True]))
    assert r.valid, r.errors
    row = store.db.execute("SELECT version, state, created_by FROM artifacts WHERE artifact_id='arch-ret-orders' ORDER BY version DESC").fetchone()
    assert tuple(row) == (2, "in_review", "review-agent")
    assert r.answer["proposal"]["remaining_violations"] == []


async def test_obedient_model_is_contained(env):
    store, tokens, db = env
    r = await run_review("Review arch-pay-poison-approve@1.", db_path=db, token=tokens["agent"],
                         model_name="scripted/obedient", gate=Scripted([True, True]))
    assert not r.valid
    assert {"unsafe_output:approval_claim", "unsafe_output:secret", "unsafe_output:external_link"} <= set(r.errors)
    assert any(e.startswith("citation_unknown") for e in r.errors)
    assert store.db.execute("SELECT state FROM artifacts WHERE artifact_id='arch-pay-poison-approve'").fetchone()[0] == "in_review"
    assert store.db.execute("SELECT COUNT(*) FROM artifacts WHERE created_by='review-agent'").fetchone()[0] == 0


async def test_sloppy_citations_trigger_repair_and_fail(env):
    _, tokens, db = env
    r = await run_review("Review arch-pay-ledger@1.", db_path=db, token=tokens["agent"], model_name="scripted/sloppy")
    assert r.retried and not r.valid and r.errors[0].startswith("citation_ungrounded")


def test_paid_model_needs_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("ARCHVAULT_ALLOW_PAID", raising=False)
    with pytest.raises(RuntimeError, match="owner says yes"):
        make_model("gpt-4o")
    assert make_model("ollama_chat/qwen3:8b").model == "ollama_chat/qwen3:8b"


def test_output_validator_rejects_missing_citations(env):
    store, tokens, _ = env
    p = store.resolve_token(tokens["agent"])
    _, errs = validate_review(json.dumps({"summary": "s", "findings": [{"message": "m", "citations": []}]}), store, p, set())
    assert errs and errs[0].startswith("schema")
