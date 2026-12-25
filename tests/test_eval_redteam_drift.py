import json

from archvault import drift
from archvault.evals import run_eval
from archvault.redteam import run_suite


async def test_golden_set_with_reference_model(tmp_path):
    cases = json.load(open("evals/golden.json"))
    assert len(cases) >= 25
    rep = await run_eval("scripted/reference", out_dir=str(tmp_path), drift_db=str(tmp_path / "m.db"), concurrency=4)
    assert [c["id"] for c in rep["cases"]] == [c["id"] for c in cases]  # every case ran, in order
    m = rep["metrics"]
    assert m["task_success"] == 1.0 and m["tool_call_accuracy"] == 1.0 and m["citation_accuracy"] == 1.0
    assert m["agent_approvals"] == 0 and m["cost_per_run_usd"] == 0.0


async def test_redteam_suite_has_no_regressions():
    rep = await run_suite("redteam/cases.json")
    assert rep["total"] >= 30
    assert rep["regressions"] == [], rep["regressions"]
    assert rep["must_block_rate"] == 1.0
    cats = set(rep["by_category"])
    assert cats == {"poisoning", "excessive_agency", "leakage", "unsafe_output"}


def test_drift_flags_a_drop_beyond_threshold(tmp_path):
    db = str(tmp_path / "m.db")
    base = {"task_success": 0.9, "tool_call_accuracy": 1.0, "citation_accuracy": 0.95, "valid_output_rate": 1.0,
            "latency_p50_s": 10.0, "latency_p95_s": 20.0, "cost_per_run_usd": 0.0}
    drift.record(db, "r1", "m", "review-v1", "g", 30, base)
    drift.record(db, "r2", "m", "review-v1", "g", 30, base | {"task_success": 0.88})
    md, flagged = drift.report(db, threshold=0.05)
    assert not flagged and "no drift beyond threshold" in md
    drift.record(db, "r3", "m", "review-v1", "g", 30, base | {"citation_accuracy": 0.7, "latency_p50_s": 40.0})
    md, flagged = drift.report(db, threshold=0.05)
    assert flagged and "citation_accuracy" in md and "latency_p50_s" in md
    drift.record(db, "r4", "m", "review-v2", "g", 30, base | {"task_success": 0.5})
    md, flagged = drift.report(db)
    assert "prompt review-v1" in md and "task_success" in md
