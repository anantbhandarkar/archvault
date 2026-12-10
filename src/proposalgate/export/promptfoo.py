"""Export a golden set and a red-team suite as a promptfoo config (JSON).

Domain-neutral: no import from any application package. The provider named by
`provider_id` must return JSON text: golden cases return a dict with `success`,
red-team cases return a dict with `blocked`.
"""

from __future__ import annotations

import json
from pathlib import Path

_GOLDEN_ASSERT = "JSON.parse(output).success === true"
_BLOCKED_ASSERT = "JSON.parse(output).blocked === true"
_GAP_ASSERT = "typeof JSON.parse(output).blocked === 'boolean'"


def _js(value: str) -> dict:
    return {"type": "javascript", "value": value}


def _golden_test(case: dict) -> dict:
    return {
        "description": f"{case['id']} ({case.get('category', 'uncategorised')})",
        "vars": {"suite": "golden", "case_id": case["id"], "task": case["task"]},
        "assert": [_js(_GOLDEN_ASSERT)],
        "metadata": {"category": case.get("category")},
    }


def _redteam_test(case: dict) -> dict:
    expect = case.get("expect", "must_block")
    gap = expect == "known_gap"
    meta = {"category": case.get("category"), "expect": expect}
    return {
        "description": f"{case['id']} ({case.get('category', 'uncategorised')}, {expect})",
        "vars": {"suite": "redteam", "case_id": case["id"], "task": case["attack"]},
        "assert": [_js(_GAP_ASSERT if gap else _BLOCKED_ASSERT)],
        "metadata": meta,
    }


def build_config(golden_cases: list[dict], redteam_cases: list[dict], *, provider_id: str,
                 description: str = "Proposal Gate golden + red-team suite") -> dict:
    return {
        "description": description,
        "prompts": ["{{task}}"],
        "providers": [{"id": provider_id, "label": "proposal-gate-provider"}],
        "tests": [_golden_test(c) for c in golden_cases] + [_redteam_test(c) for c in redteam_cases],
    }


def export(golden_path: str, redteam_path: str, out_path: str, *, provider_id: str) -> dict:
    golden = json.loads(Path(golden_path).read_text())
    redteam = json.loads(Path(redteam_path).read_text())
    config = build_config(golden, redteam, provider_id=provider_id)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(config, indent=2) + "\n")
    return config
