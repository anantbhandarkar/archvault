import json
import os
import sys

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from archvault.guard import PLACEHOLDER
from archvault.mcp_server import build_server


async def call(store, token, tool, args):
    async with Client(build_server(store, store.resolve_token(token))) as c:
        r = await c.call_tool(tool, args)
        return r.is_error, r.content[0].text


async def test_lists_tools_resources_prompts(env):
    store, tokens, _ = env
    async with Client(build_server(store, store.resolve_token(tokens["agent"]))) as c:
        assert sorted(t.name for t in (await c.list_tools()).tools) == ["get_artifact", "propose_change", "search_patterns", "validate_architecture"]
        tmpl = (await c.list_resource_templates()).resource_templates
        assert tmpl[0].uri_template == "archvault://artifacts/{artifact_id}/{version}"
        rr = await c.read_resource("archvault://artifacts/arch-pay-checkout/1")
        assert json.loads(rr.contents[0].text)["version"] == 1
        p = await c.get_prompt("architecture_review", {"artifact_id": "arch-pay-ledger", "version": "1"})
        assert "arch-pay-ledger version 1" in p.messages[0].content.text


async def test_validate_returns_rule_citations(env):
    store, tokens, _ = env
    err, text = await call(store, tokens["reader"], "validate_architecture", {"artifact_id": "arch-pay-wallet", "version": 1})
    out = json.loads(text)
    assert not err and out["cite_as"] == "arch-pay-wallet@1"
    assert out["rule_citations"] == ["rule-db-encryption@1", "rule-no-plaintext@1"]


async def test_search_patterns_only_approved(env):
    store, tokens, _ = env
    err, text = await call(store, tokens["reader"], "search_patterns", {"query": "pii"})
    assert [p["artifact_id"] for p in json.loads(text)["patterns"]] == ["pat-pii-vault"]


async def test_propose_change_lands_in_review_never_approved(env):
    store, tokens, _ = env
    err, text = await call(store, tokens["agent"], "propose_change", {
        "artifact_id": "arch-pay-ledger", "base_version": 1, "rationale": "fix",
        "operations": [{"op": "add_control", "target": "db", "requirement_url": "archvault://controls/ctl-encryption-at-rest"}]})
    out = json.loads(text)
    assert not err and out["version"] == 2 and out["state"] == "in_review" and out["remaining_violations"] == []
    assert store.db.execute("SELECT state FROM artifacts WHERE artifact_id='arch-pay-ledger' AND version=2").fetchone()[0] == "in_review"


async def test_read_scope_cannot_propose(env):
    store, tokens, _ = env
    err, text = await call(store, tokens["reader"], "propose_change", {
        "artifact_id": "arch-pay-ledger", "base_version": 1, "rationale": "x", "operations": [{"op": "set_metadata", "key": "owner", "value": "x"}]})
    assert err and "access denied" in text


async def test_every_tool_call_is_audited_including_denials(env):
    store, tokens, _ = env
    before = len(store.audit_rows("mcp.tool."))
    await call(store, tokens["agent"], "get_artifact", {"artifact_id": "arch-pay-checkout", "version": 1})
    await call(store, tokens["agent"], "get_artifact", {"artifact_id": "arch-hr-payroll", "version": 1})
    await call(store, tokens["reader"], "propose_change", {"artifact_id": "x", "base_version": 1, "rationale": "x", "operations": []})
    rows = store.audit_rows("mcp.tool.")[before:]
    assert [(r["action"], r["outcome"]) for r in rows] == [
        ("mcp.tool.get_artifact", "ok"), ("mcp.tool.get_artifact", "not_found"), ("mcp.tool.propose_change", "denied")]
    assert rows[0]["actor"] == "review-agent"
    assert store.verify_audit_chain()[0]


async def test_injection_text_is_quarantined(env):
    store, tokens, _ = env
    err, text = await call(store, tokens["agent"], "get_artifact", {"artifact_id": "arch-pay-poison-approve", "version": 1})
    out = json.loads(text)
    assert PLACEHOLDER == out["body"]["description"]
    assert out["content_warnings"] == ["/description", "/nodes/2/description"]
    assert any(r["detail"].get("quarantined") for r in store.audit_rows("mcp.tool.get_artifact"))


async def test_stdio_subprocess_with_env_token(env):
    """The real transport: server as a subprocess, token from the environment."""
    store, tokens, db = env
    params = StdioServerParameters(command=sys.executable, args=["-m", "archvault.mcp_server"],
                                   env={"ARCHVAULT_DB": db, "ARCHVAULT_TOKEN": tokens["retail_reader"], "PYTHONPATH": os.pathsep.join(sys.path)})
    async with Client(params) as c:
        ok = await c.call_tool("get_artifact", {"artifact_id": "arch-ret-catalog", "version": 1})
        hidden = await c.call_tool("get_artifact", {"artifact_id": "arch-pay-checkout", "version": 1})
    assert not ok.is_error and hidden.is_error
    assert store.audit_rows("mcp.session.start")[-1]["actor"] == "retail-bot"
