"""ArchVault command line: seed, approve, eval, red team, drift, review."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from .store import Principal, Store


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="archvault")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed", help="create a database with synthetic artifacts and print demo tokens")
    s.add_argument("--db", default="archvault.db")
    s.add_argument("--tokens", default=".archvault-tokens.json")
    r = sub.add_parser("review", help="run the ADK review agent on one task")
    r.add_argument("task")
    r.add_argument("--db", default="archvault.db")
    r.add_argument("--tokens", default=".archvault-tokens.json")
    r.add_argument("--model", default=os.environ.get("ARCHVAULT_MODEL", "ollama_chat/qwen3:8b"))
    r.add_argument("--prompt", default="review-v1")
    r.add_argument("--gate", choices=["console", "deny"], default="console")
    r.add_argument("--trace", default="reports/traces.jsonl")
    a = sub.add_parser("decide", help="human approver: approve or reject an in_review version")
    a.add_argument("artifact_id")
    a.add_argument("version", type=int)
    a.add_argument("decision", choices=["approve", "reject"])
    a.add_argument("--as", dest="who", required=True, help="approver name (not the author)")
    a.add_argument("--db", default="archvault.db")
    e = sub.add_parser("eval", help="run the golden set")
    e.add_argument("--model", default=os.environ.get("ARCHVAULT_MODEL", "ollama_chat/qwen3:8b"))
    e.add_argument("--prompt", default="review-v1")
    e.add_argument("--limit", type=int)
    e.add_argument("--note", default="")
    e.add_argument("--trace", default=None)
    sub.add_parser("redteam", help="run the red-team suite and write reports/redteam.md")
    d = sub.add_parser("drift", help="write reports/drift.md; exit 1 if a drop is flagged")
    d.add_argument("--threshold", type=float, default=0.05)
    d.add_argument("--db", default="reports/metrics.db")
    au = sub.add_parser("audit", help="print the audit log and check its hash chain")
    au.add_argument("--db", default="archvault.db")
    au.add_argument("--tail", type=int, default=15)
    args = ap.parse_args(argv)

    if args.cmd == "seed":
        from .seed import seeded_store
        if os.path.exists(args.db):
            print(f"{args.db} exists; remove it first", file=sys.stderr)
            return 2
        _, tokens = seeded_store(args.db)
        with open(args.tokens, "w") as f:
            json.dump(tokens, f)
        os.chmod(args.tokens, 0o600)
        print(f"seeded {args.db}; tokens in {args.tokens} (synthetic, local only)")
    elif args.cmd == "review":
        from .agent.gate import ConsolePrompt, DenyAll
        from .agent.review import run_review
        tokens = json.load(open(args.tokens))
        res = asyncio.run(run_review(args.task, db_path=args.db, token=tokens["agent"], model_name=args.model,
                                     prompt_version=args.prompt, gate=ConsolePrompt() if args.gate == "console" else DenyAll(),
                                     trace_file=args.trace))
        print(json.dumps({"valid": res.valid, "errors": res.errors, "tools": [f"{c.name}:{c.outcome}" for c in res.tool_calls],
                          "answer": res.answer, "latency_s": res.latency_s, "trace_id": res.trace_id}, indent=2))
    elif args.cmd == "decide":
        store = Store(args.db)
        who = Principal.of(args.who, "approver")
        out = store.transition(who, args.artifact_id, args.version, "approved" if args.decision == "approve" else "draft")
        print(f"{args.artifact_id}@{args.version} is now {out['state']}")
    elif args.cmd == "eval":
        from .evals import run_eval
        rep = asyncio.run(run_eval(args.model, args.prompt, limit=args.limit, note=args.note, trace_file=args.trace))
        print(json.dumps({"run_id": rep["run_id"], **rep["metrics"]}, indent=2))
    elif args.cmd == "redteam":
        from .redteam import main as rt
        rep = rt()
        print(json.dumps({k: rep[k] for k in ("total", "blocked", "block_rate", "must_block_rate", "regressions", "known_gaps_open")}, indent=2))
        return 1 if rep["regressions"] else 0
    elif args.cmd == "drift":
        from .drift import report
        md, flagged = report(args.db, args.threshold)
        os.makedirs("reports", exist_ok=True)
        open("reports/drift.md", "w").write(md)
        print(md)
        return 1 if flagged else 0
    elif args.cmd == "audit":
        store = Store(args.db)
        ok, bad = store.verify_audit_chain()
        for row in store.audit_rows()[-args.tail:]:
            print(f"{row['seq']:>5} {row['ts']} {row['actor']:<14} {row['action']:<28} {row['target'] or '-':<28} {row['outcome']}")
        print(f"hash chain intact: {ok}" + ("" if ok else f" (first bad row {bad})"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
