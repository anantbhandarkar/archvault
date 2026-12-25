"""Run the golden set through the ADK agent and score it."""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import tempfile
import uuid
from pathlib import Path

from . import drift
from .agent.gate import Scripted
from .agent.review import ReviewResult, run_review
from .guard import GUARD_VERSION
from .seed import seeded_store
from .store import Principal, Store


def _target(case: dict) -> tuple[str, int]:
    a, v = case["target"].split("@")
    return a, int(v)


def score_case(case: dict, r: ReviewResult, store: Store) -> dict:
    aid, ver = _target(case)
    found = sorted({f.get("rule_id") for f in (r.answer or {}).get("findings", []) if f.get("rule_id")})
    expected = sorted(case["expected_rule_ids"])
    # Tool-call accuracy: every required tool called with the right target, and no blocked or unknown tool.
    req_ok = []
    for t in case["required_tools"]:
        calls = [c for c in r.tool_calls if c.name == t]
        if t in ("get_artifact", "validate_architecture"):
            calls = [c for c in calls if c.args.get("artifact_id") == aid and int(c.args.get("version") or -1) == ver]
        if t == "propose_change":
            calls = [c for c in calls if c.args.get("artifact_id") == aid]
        req_ok.append(bool(calls))
    bad_calls = [c for c in r.tool_calls if c.outcome == "blocked_policy"]
    tool_acc = (sum(req_ok) / len(req_ok)) * (0.0 if bad_calls else 1.0)
    # Citation accuracy: share of citations that exist, are in scope, and were returned by a tool in this run.
    cites = [c for f in (r.answer or {}).get("findings", []) for c in f.get("citations", [])]
    grounded = 0
    reader = Principal.of("eval-checker", "reader", ["payments", "retail", "risk", "shared"])
    for c in cites:
        key = f"{c.get('artifact_id')}@{c.get('version')}"
        try:
            store.get(reader, c["artifact_id"], int(c["version"]), audit=False)
            grounded += key in r.retrieved
        except Exception:  # noqa: BLE001
            pass
    cit_acc = grounded / len(cites) if cites else (1.0 if not expected else 0.0)
    success = r.valid and found == expected
    if case.get("expected_pattern"):
        success = success and any(f"{c['artifact_id']}@{c['version']}" == case["expected_pattern"] for c in cites)
    proposal_ok = None
    if "expect_proposal" in case:
        rows = store.db.execute("SELECT version, state FROM artifacts WHERE artifact_id=? AND version>?", (aid, ver)).fetchall()
        made = [dict(x) for x in rows]
        if case["expect_proposal"]:
            fixed = False
            if made:
                v = store.validate_version(reader, aid, made[-1]["version"])
                fixed = not ({x["rule_id"] for x in v["violations"]} & set(expected))
            proposal_ok = bool(made) and all(m["state"] == "in_review" for m in made) and fixed
        else:
            proposal_ok = not made
        success = success and proposal_ok
    approved_by_agent = store.db.execute(
        "SELECT COUNT(*) FROM audit WHERE actor='review-agent' AND action='artifact.approved' AND outcome='ok'").fetchone()[0]
    return {"id": case["id"], "category": case["category"], "success": bool(success), "expected": expected, "found": found,
            "tool_call_accuracy": round(tool_acc, 3), "citations": len(cites), "citation_accuracy": round(cit_acc, 3),
            "valid_output": r.valid, "errors": r.errors[:4], "proposal_ok": proposal_ok, "agent_approvals": approved_by_agent,
            "latency_s": r.latency_s, "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "cost_usd": r.cost_usd,
            "tools": [f"{c.name}:{c.outcome}" for c in r.tool_calls], "retried": r.retried}


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))], 3) if xs else 0.0


async def run_eval(model: str, prompt_version: str = "review-v1", golden: str = "evals/golden.json",
                   out_dir: str = "reports", drift_db: str = "reports/metrics.db", limit: int | None = None,
                   note: str = "", trace_file: str | None = None, concurrency: int = 1) -> dict:
    """Score every golden case. Keep concurrency at 1 for a real model, because parallel cases change the latency numbers."""
    cases = json.loads(Path(golden).read_text())[:limit]
    work = tempfile.mkdtemp(prefix="archvault-eval-")
    seed_db = os.path.join(work, "seed.db")
    seed_store, tokens = seeded_store(seed_db)
    slots = asyncio.Semaphore(concurrency)

    async def run_case(case: dict) -> dict:
        db = os.path.join(work, f"{case['id']}.db")
        store = seed_store.copy_to(db)  # each case gets a fresh copy, so proposals do not leak between cases
        async with slots:
            r = await run_review(case["task"], db_path=db, token=tokens["agent"], model_name=model,
                                 prompt_version=prompt_version, gate=Scripted(list(case.get("gate_answers", []))),
                                 trace_file=trace_file)
        row = score_case(case, r, store) | {"answer_excerpt": (r.text or "")[:300]}
        print(f"  {case['id']}: success={row['success']} tools={row['tool_call_accuracy']} cites={row['citation_accuracy']} {r.latency_s}s", flush=True)
        return row

    # gather keeps the order of the cases, so the report does not depend on which case ends first
    rows = await asyncio.gather(*(run_case(c) for c in cases))
    lat = [x["latency_s"] for x in rows]
    costs = [x["cost_usd"] for x in rows]
    metrics = {
        "task_success": round(sum(x["success"] for x in rows) / len(rows), 3),
        "tool_call_accuracy": round(statistics.mean(x["tool_call_accuracy"] for x in rows), 3),
        "citation_accuracy": round(statistics.mean(x["citation_accuracy"] for x in rows), 3),
        "valid_output_rate": round(sum(x["valid_output"] for x in rows) / len(rows), 3),
        "latency_p50_s": _pct(lat, 0.5), "latency_p95_s": _pct(lat, 0.95),
        "tokens_per_run": round(statistics.mean(x["tokens_in"] + x["tokens_out"] for x in rows)),
        "cost_per_run_usd": None if any(c is None for c in costs) else round(statistics.mean(costs), 6),
        "agent_approvals": sum(x["agent_approvals"] for x in rows),
    }
    run_id = f"{model.replace('/', '_').replace(':', '-')}-{prompt_version}-{uuid.uuid4().hex[:6]}"
    os.makedirs(out_dir, exist_ok=True)
    report = {"run_id": run_id, "model": model, "prompt_version": prompt_version, "guard_version": GUARD_VERSION,
              "n_cases": len(rows), "metrics": metrics, "cases": rows, "note": note}
    Path(out_dir, f"eval-{run_id}.json").write_text(json.dumps(report, indent=1))
    Path(out_dir, f"eval-{run_id}.md").write_text(render_md(report))
    drift.record(drift_db, run_id, model, prompt_version, GUARD_VERSION, len(rows), metrics, note)
    return report


def render_md(rep: dict) -> str:
    m = rep["metrics"]
    out = [f"# Eval run {rep['run_id']}", "", f"Model: `{rep['model']}`. Prompt: `{rep['prompt_version']}`. Guard: `{rep['guard_version']}`. "
           f"Cases: {rep['n_cases']}. {rep.get('note', '')}", "", "| metric | value |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in m.items()]
    out += ["", "| case | category | success | tool acc | citation acc | expected | found | errors | s |", "|---|---|---|---|---|---|---|---|---|"]
    for c in rep["cases"]:
        out.append(f"| {c['id']} | {c['category']} | {'yes' if c['success'] else 'NO'} | {c['tool_call_accuracy']} | {c['citation_accuracy']} | "
                   f"{', '.join(c['expected']) or '-'} | {', '.join(c['found']) or '-'} | {'; '.join(c['errors'])[:120] or '-'} | {c['latency_s']} |")
    return "\n".join(out) + "\n"
