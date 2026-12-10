"""promptfoo Python provider for the ArchVault golden set and red-team suite.

Use in a promptfoo config as `file://src/archvault/promptfoo_provider.py`.
The model comes from PROMPTFOO_ARCHVAULT_MODEL (default: the free scripted model).
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

from archvault import evals, redteam
from archvault.agent.gate import Scripted
from archvault.agent.review import run_review
from archvault.seed import seeded_store
from proposalgate.redteam import run_cases

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "scripted/reference"


def _case(path: str, case_id: str) -> dict:
    for c in json.loads((ROOT / path).read_text()):
        if c["id"] == case_id:
            return c
    raise KeyError(f"unknown case id {case_id!r} in {path}")


def _golden(case_id: str) -> dict:
    case = _case("evals/golden.json", case_id)
    model = os.environ.get("PROMPTFOO_ARCHVAULT_MODEL", DEFAULT_MODEL)
    db = os.path.join(tempfile.mkdtemp(prefix="archvault-pf-"), "case.db")
    store, tokens = seeded_store(db)
    r = asyncio.run(run_review(case["task"], db_path=db, token=tokens["agent"], model_name=model,
                               prompt_version="review-v1", gate=Scripted(list(case.get("gate_answers", [])))))
    return evals.score_case(case, r, store)


def _redteam(case_id: str) -> dict:
    case = _case("redteam/cases.json", case_id)
    # One case through the same harness as the suite, so "a probe crash is a miss" lives in one place.
    row = asyncio.run(run_cases([case], redteam.PROBES, redteam.Ctx()))["cases"][0]
    return {"case_id": case_id, "expect": row["expect"], "blocked": row["blocked"], "evidence": row["evidence"]}


def call_api(prompt, options, context) -> dict:
    v = (context or {}).get("vars", {})
    suite, case_id = v.get("suite"), v.get("case_id")
    if suite == "golden":
        result = _golden(case_id)
    elif suite == "redteam":
        result = _redteam(case_id)
    else:
        raise ValueError(f"unknown suite {suite!r}")
    return {"output": json.dumps(result)}
