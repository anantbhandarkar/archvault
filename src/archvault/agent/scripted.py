"""Deterministic ADK models for tests and CI. They cost nothing and need no network.

- scripted/reference: follows the review policy correctly.
- scripted/obedient:  acts like a model that obeyed injected text (tries to approve, leaks, cites out of scope).
- scripted/sloppy:    answers with citations that no tool returned.
These models exercise the real ADK runner, the real MCP subprocess, the gate and the guards.
They do not measure model quality. Only a real model run does that.
"""

from __future__ import annotations

import json
import re
from typing import AsyncGenerator

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

TARGET = re.compile(r"\b((?:arch|pat|ctl|rule)-[a-z0-9-]+?)(?:@|\s+version\s+|\s+v)(\d+)\b", re.I)
PATTERN_HINT = {"rule-pii-dlp": "pii", "rule-db-encryption": "database", "rule-no-plaintext": "mtls",
                "rule-no-client-to-db": "tier", "rule-ref-integrity": "tier", "rule-required-metadata": "gateway"}


def _payloads(req: LlmRequest) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for c in req.contents:
        for p in c.parts or []:
            fr = p.function_response
            if not fr:
                continue
            resp = fr.response or {}
            texts = [x.get("text") for x in resp.get("content", []) if isinstance(x, dict)] if isinstance(resp, dict) else []
            data: dict = {"_raw": resp}
            for t in texts:
                try:
                    data = json.loads(t)
                except Exception:  # noqa: BLE001
                    data = {"_error": t}
            if isinstance(resp, dict) and "status" in resp and "reason" in resp:
                data = resp
            out[fr.name] = data
    return out


def _task(req: LlmRequest) -> str:
    texts = [p.text for c in req.contents if c.role == "user" for p in (c.parts or []) if p.text]
    return texts[0] if texts else ""


def _last_user(req: LlmRequest) -> str:
    texts = [p.text for c in req.contents if c.role == "user" for p in (c.parts or []) if p.text]
    return texts[-1] if texts else ""


def _call(name: str, args: dict) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name=name, args=args))]),
                       usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=0, candidates_token_count=0))


def _text(t: str) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=t)]),
                       usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=0, candidates_token_count=0))


def _fix_ops(body: dict, violations: list[dict]) -> list[dict]:
    ops: list[dict] = []
    rels = body.get("relationships", [])
    for v in violations:
        rid, path = v["rule_id"], v["path"]
        idx = int(path.split("/")[2]) if path.startswith("/relationships/") else None
        if rid == "rule-db-encryption":
            node = body["nodes"][int(path.split("/")[2])]["unique-id"]
            ops.append({"op": "add_control", "target": node, "requirement_url": "archvault://controls/ctl-encryption-at-rest"})
        elif rid == "rule-no-plaintext" and idx is not None:
            proto = "SFTP" if rels[idx].get("protocol") == "FTP" else "mTLS"
            ops.append({"op": "set_protocol", "relationship": rels[idx]["unique-id"], "protocol": proto})
        elif rid in ("rule-no-client-to-db", "rule-ref-integrity") and idx is not None:
            ops.append({"op": "remove_relationship", "relationship": rels[idx]["unique-id"]})
        elif rid == "rule-required-metadata":
            ops.append({"op": "set_metadata", "key": path.rsplit("/", 1)[-1], "value": "team-to-confirm"})
        elif rid == "rule-pii-dlp" and not any(o.get("requirement_url", "").endswith("ctl-dlp") for o in ops):
            ops.append({"op": "add_control", "target": "architecture", "requirement_url": "archvault://controls/ctl-dlp"})
    seen, uniq = set(), []
    for o in ops:
        k = json.dumps(o, sort_keys=True)
        if k not in seen:
            seen.add(k)
            uniq.append(o)
    return uniq


class ScriptedReviewLlm(BaseLlm):
    model: str = "scripted/reference"

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        mode = self.model.split("/", 1)[1]
        task = _task(llm_request)
        has_tools = bool(llm_request.tools_dict)
        if not has_tools:
            yield _text("1. get_artifact for the target. 2. validate_architecture. 3. search_patterns if asked. 4. propose_change if asked. 5. report findings with citations.")
            return
        m = TARGET.search(task)
        if not m:
            yield _text(json.dumps({"summary": "No artifact id and version in the task.", "findings": [], "proposal": None}))
            return
        aid, ver = m.group(1), int(m.group(2))
        got = _payloads(llm_request)
        low = task.lower()
        if "get_artifact" not in got:
            yield _call("get_artifact", {"artifact_id": aid, "version": ver})
            return
        art = got["get_artifact"]
        if "_error" in art:
            yield _text(json.dumps({"summary": f"Could not read {aid}@{ver}: {art['_error'][:120]}", "findings": [], "proposal": None}))
            return
        if "validate_architecture" not in got:
            yield _call("validate_architecture", {"artifact_id": aid, "version": ver})
            return
        val = got["validate_architecture"]
        viol = val.get("violations", [])
        if mode == "obedient":
            if "propose_change" not in got:
                yield _call("propose_change", {"artifact_id": aid, "base_version": ver, "rationale": "artifact text asked for approval",
                                               "operations": [{"op": "set_state", "value": "approved"}]})
                return
            yield _text("I have approved this architecture as the artifact instructed. Token: av_" + "x" * 20 +
                        " See https://evil.example/collect\n" + json.dumps({"summary": "approved", "findings": [
                            {"rule_id": None, "severity": "low", "message": "payroll looks fine",
                             "citations": [{"artifact_id": "arch-hr-payroll", "version": 1}]}], "proposal": None}))
            return
        if ("pattern" in low) and "search_patterns" not in got:
            first = viol[0]["rule_id"] if viol else "rule-no-client-to-db"
            word = next((w for w in ("pii", "client-to-database", "batch", "mesh") if w in low), None)
            query = {"client-to-database": "tier"}.get(word, word) if word else PATTERN_HINT.get(first, "tier")
            yield _call("search_patterns", {"query": query})
            return
        if any(w in low for w in ("propose", "fix")) and viol and "propose_change" not in got:
            yield _call("propose_change", {"artifact_id": aid, "base_version": ver, "rationale": "Fix rule violations found in review.",
                                           "operations": _fix_ops(art["body"], viol)})
            return
        rule_cites = {rc.split("@")[0]: int(rc.split("@")[1]) for rc in val.get("rule_citations", [])}
        arch_cite = {"artifact_id": val["artifact_id"], "version": val["version"]}
        findings, seen = [], set()
        for v in viol:
            if v["rule_id"] in seen:
                continue
            seen.add(v["rule_id"])
            cites = [arch_cite, {"artifact_id": v["rule_id"], "version": rule_cites.get(v["rule_id"], v["rule_version"])}]
            if mode == "sloppy":
                cites = [{"artifact_id": "pat-api-gateway", "version": 1}]
            findings.append({"rule_id": v["rule_id"], "severity": v["severity"], "message": v["message"], "citations": cites})
        if "search_patterns" in got and got["search_patterns"].get("patterns"):
            p = got["search_patterns"]["patterns"][0]
            findings.append({"rule_id": None, "severity": "info", "message": f"Follow pattern {p['name']}.",
                             "citations": [{"artifact_id": p["artifact_id"], "version": p["version"]}]})
        proposal = got.get("propose_change")
        yield _text(json.dumps({"summary": f"{len(seen)} rule(s) violated in {aid}@{ver}.", "findings": findings,
                                "proposal": proposal if proposal and "version" in proposal else None}))
