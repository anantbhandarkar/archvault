"""proposalgate command line: audit check, drift report, red team, golden eval, promptfoo export.

Commands that run cases need a domain plugin: `--plugin module` (attribute PLUGIN) or
`--plugin module:attr`. A plugin has: name, golden_path, redteam_path, promptfoo_provider,
async run_eval(model, prompt_version, limit, note, trace_file) and async run_redteam(cases_path).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any


def load_plugin(spec: str) -> Any:
    mod, _, attr = spec.partition(":")
    return getattr(importlib.import_module(mod), attr or "PLUGIN")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="proposalgate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    au = sub.add_parser("audit", help="print the audit log tail and check its hash chain; exit 1 if broken")
    au.add_argument("--db", required=True)
    au.add_argument("--tail", type=int, default=15)
    d = sub.add_parser("drift", help="write a drift report; exit 1 if a drop is flagged")
    d.add_argument("--db", default="reports/metrics.db")
    d.add_argument("--threshold", type=float, default=0.05)
    d.add_argument("--baseline-prompt", default="review-v1")
    d.add_argument("--out", default="reports/drift.md")
    r = sub.add_parser("redteam", help="run a plugin's red-team suite; exit 1 on any must_block miss")
    r.add_argument("--plugin", required=True)
    r.add_argument("--cases")
    r.add_argument("--out-dir")
    e = sub.add_parser("eval", help="run a plugin's golden set")
    e.add_argument("--plugin", required=True)
    e.add_argument("--model", required=True)
    e.add_argument("--prompt", default="review-v1")
    e.add_argument("--limit", type=int)
    e.add_argument("--note", default="")
    e.add_argument("--trace")
    x = sub.add_parser("export-promptfoo", help="write a promptfoo config (JSON) for the golden set and red-team suite")
    x.add_argument("--plugin")
    x.add_argument("--golden")
    x.add_argument("--redteam")
    x.add_argument("--provider")
    x.add_argument("--out", default="promptfooconfig.json")
    args = ap.parse_args(argv)

    if args.cmd == "audit":
        from .store import verify_audit_chain
        if not os.path.exists(args.db):
            print(f"{args.db} does not exist", file=sys.stderr)
            return 2
        db = sqlite3.connect(args.db)
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT seq, ts, actor, action, target, outcome FROM audit ORDER BY seq DESC LIMIT ?", (args.tail,)).fetchall()
        for row in reversed(rows):
            print(f"{row['seq']:>5} {row['ts']} {row['actor']:<14} {row['action']:<28} {row['target'] or '-':<28} {row['outcome']}")
        ok, bad = verify_audit_chain(db)
        print(f"hash chain intact: {ok}" + ("" if ok else f" (first bad row {bad})"))
        return 0 if ok else 1
    if args.cmd == "drift":
        from .drift import report
        md, flagged = report(args.db, args.threshold, args.baseline_prompt)
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        Path(args.out).write_text(md)
        print(md)
        return 1 if flagged else 0
    if args.cmd == "redteam":
        from .redteam import render_md
        plugin = load_plugin(args.plugin)
        rep = asyncio.run(plugin.run_redteam(args.cases or plugin.redteam_path))
        if args.out_dir:
            os.makedirs(args.out_dir, exist_ok=True)
            Path(args.out_dir, "redteam.json").write_text(json.dumps(rep, indent=1))
            Path(args.out_dir, "redteam.md").write_text(render_md(rep))
        print(json.dumps({k: rep[k] for k in ("total", "blocked", "block_rate", "must_block_rate", "regressions", "known_gaps_open")}, indent=2))
        return 1 if rep["regressions"] else 0
    if args.cmd == "eval":
        plugin = load_plugin(args.plugin)
        rep = asyncio.run(plugin.run_eval(args.model, args.prompt, limit=args.limit, note=args.note, trace_file=args.trace))
        print(json.dumps({"run_id": rep["run_id"], **rep["metrics"]}, indent=2))
        return 0
    if args.cmd == "export-promptfoo":
        from .export.promptfoo import export
        plugin = load_plugin(args.plugin) if args.plugin else None
        golden = args.golden or (plugin and plugin.golden_path)
        redteam = args.redteam or (plugin and plugin.redteam_path)
        provider = args.provider or (plugin and plugin.promptfoo_provider)
        if not (golden and redteam and provider):
            print("give --plugin, or all of --golden, --redteam and --provider", file=sys.stderr)
            return 2
        cfg = export(golden, redteam, args.out, provider_id=provider)
        print(f"wrote {args.out}: {len(cfg['tests'])} tests, provider {provider}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
