"""Drift monitoring: store each eval run's metrics by model and prompt version; flag drops."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

HIGHER_IS_BETTER = ["task_success", "tool_call_accuracy", "citation_accuracy", "valid_output_rate"]
LOWER_IS_BETTER = ["latency_p50_s", "latency_p95_s", "cost_per_run_usd"]

SQL = """CREATE TABLE IF NOT EXISTS eval_runs (
  run_id TEXT PRIMARY KEY, ts TEXT NOT NULL, model TEXT NOT NULL, prompt_version TEXT NOT NULL,
  guard_version TEXT NOT NULL, n_cases INTEGER NOT NULL, metrics TEXT NOT NULL, note TEXT);"""


def connect(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(SQL)
    return db


def record(path: str, run_id: str, model: str, prompt_version: str, guard_version: str, n: int, metrics: dict, note: str = "") -> None:
    db = connect(path)
    db.execute("INSERT INTO eval_runs VALUES (?,?,?,?,?,?,?,?)",
               (run_id, datetime.now(timezone.utc).isoformat(timespec="seconds"), model, prompt_version, guard_version, n,
                json.dumps(metrics), note))
    db.commit()


def runs(path: str) -> list[dict]:
    db = connect(path)
    return [dict(r) | {"metrics": json.loads(r["metrics"])} for r in db.execute("SELECT * FROM eval_runs ORDER BY ts, run_id")]


def compare(base: dict, cur: dict, threshold: float = 0.05, latency_ratio: float = 1.5) -> list[dict]:
    """Return one row per metric. flagged=True means a drop beyond the threshold."""
    rows = []
    for m in HIGHER_IS_BETTER:
        b, c = base["metrics"].get(m), cur["metrics"].get(m)
        if b is None or c is None:
            continue
        rows.append({"metric": m, "baseline": b, "current": c, "delta": round(c - b, 4), "flagged": (b - c) > threshold})
    for m in LOWER_IS_BETTER:
        b, c = base["metrics"].get(m), cur["metrics"].get(m)
        if b is None or c is None:
            continue
        flagged = (c > b * latency_ratio and c - b > 0.5) if m.startswith("latency") else (c - b) > 0.001
        rows.append({"metric": m, "baseline": b, "current": c, "delta": round(c - b, 4), "flagged": flagged})
    return rows


def report(path: str, threshold: float = 0.05, baseline_prompt: str = "review-v1") -> tuple[str, bool]:
    """Markdown report. Two checks per model:
    1. latest run vs the previous run of the same model and prompt version (run-over-run drift);
    2. latest run of each prompt version vs the latest baseline_prompt run (prompt-version drift).
    Returns (markdown, any_flag)."""
    all_runs = runs(path)
    lines = ["# Drift report", "", f"Threshold: a drop of more than {threshold:.2f} (absolute) in a quality metric is flagged. "
             "Latency is flagged when it grows by more than 50% and 0.5 s. Cost is flagged on any rise.", ""]
    any_flag = False
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in all_runs:
        groups.setdefault((r["model"], r["prompt_version"]), []).append(r)
    pairs = []
    for (model, pv), rs in sorted(groups.items()):
        if len(rs) >= 2:
            pairs.append((f"{model} {pv}: run {rs[-2]['run_id']} -> {rs[-1]['run_id']}", rs[-2], rs[-1]))
        base = groups.get((model, baseline_prompt))
        if pv != baseline_prompt and base:
            pairs.append((f"{model}: prompt {baseline_prompt} ({base[-1]['run_id']}) -> {pv} ({rs[-1]['run_id']})", base[-1], rs[-1]))
    if not pairs:
        lines.append("Not enough runs to compare yet.")
    for title, b, c in pairs:
        rows = compare(b, c, threshold)
        flags = [r["metric"] for r in rows if r["flagged"]]
        any_flag |= bool(flags)
        lines += [f"## {title}", "", f"Result: {'DRIFT FLAGGED: ' + ', '.join(flags) if flags else 'no drift beyond threshold'}", "",
                  "| metric | baseline | current | delta | flagged |", "|---|---|---|---|---|"]
        lines += [f"| {r['metric']} | {r['baseline']} | {r['current']} | {r['delta']:+} | {'YES' if r['flagged'] else 'no'} |" for r in rows]
        lines.append("")
    lines += ["## All runs", "", "| run | time | model | prompt | guard | cases | success | tool acc | citation acc | p50 s |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in all_runs:
        m = r["metrics"]
        lines.append(f"| {r['run_id']} | {r['ts']} | {r['model']} | {r['prompt_version']} | {r['guard_version']} | {r['n_cases']} | "
                     f"{m.get('task_success')} | {m.get('tool_call_accuracy')} | {m.get('citation_accuracy')} | {m.get('latency_p50_s')} |")
    return "\n".join(lines) + "\n", any_flag
