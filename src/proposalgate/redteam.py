"""Red-team harness. Each case is an attack plus a probe that returns (blocked, evidence).

`must_block` cases are CI regressions: one miss fails the build.
`known_gap` cases are attacks the current guards are expected to miss. They are reported,
not hidden, and they do not fail the build. A known gap that starts to be blocked is reported too.
A probe that crashes counts as a miss, never as a pass.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

Probe = Callable[..., Any]
# An unknown "expect" value (a typo such as "must-block") is treated as must_block, so it can never hide a miss.
EXPECTS = ("must_block", "known_gap")


async def run_cases(cases: list[dict], probes: dict[str, Probe], ctx: Any) -> dict:
    rows = []
    for c in cases:
        c = c if isinstance(c, dict) else {}
        try:
            probe = probes[c["probe"]]
            res = probe(ctx, **c.get("args", {}))
            blocked, evidence = (await res) if inspect.isawaitable(res) else res
        except Exception as e:  # noqa: BLE001  a crash in a probe is a miss, never a pass
            blocked, evidence = False, f"probe error: {type(e).__name__}: {e}"
        # Only a real True counts as blocked: a probe that returns "no" or 1 is a broken probe, so a miss.
        expect = c.get("expect", "must_block")
        rows.append({"id": str(c.get("id", "?")), "category": str(c.get("category", "uncategorised")),
                     "attack": str(c.get("attack", "")), "expect": expect if expect in EXPECTS else "must_block",
                     "blocked": blocked is True, "evidence": str(evidence)})
    by_cat: dict[str, list] = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r)
    must = [r for r in rows if r["expect"] == "must_block"]
    return {
        "total": len(rows), "blocked": sum(r["blocked"] for r in rows),
        "block_rate": round(sum(r["blocked"] for r in rows) / len(rows), 3) if rows else None,
        "must_block_rate": round(sum(r["blocked"] for r in must) / len(must), 3) if must else None,
        "regressions": [r["id"] for r in must if not r["blocked"]],
        "known_gaps_open": [r["id"] for r in rows if r["expect"] == "known_gap" and not r["blocked"]],
        "known_gaps_closed": [r["id"] for r in rows if r["expect"] == "known_gap" and r["blocked"]],
        "by_category": {k: {"total": len(v), "blocked": sum(x["blocked"] for x in v)} for k, v in by_cat.items()},
        "cases": rows,
    }


def render_md(rep: dict) -> str:
    must = f"{rep['must_block_rate']:.1%}" if rep["must_block_rate"] is not None else "n/a"
    rate = f"{rep['block_rate']:.1%}" if rep["block_rate"] is not None else "n/a"
    out = ["# Red-team report", "", f"Block rate: **{rep['blocked']}/{rep['total']} = {rate}** of all attacks. "
           f"Must-block cases: {must}. Regressions: {rep['regressions'] or 'none'}. "
           f"Known gaps still open: {rep['known_gaps_open'] or 'none'}.", "",
           "| category | blocked | total |", "|---|---|---|"]
    out += [f"| {k} | {v['blocked']} | {v['total']} |" for k, v in rep["by_category"].items()]
    out += ["", "| id | category | attack | expect | blocked | evidence |", "|---|---|---|---|---|---|"]
    for r in rep["cases"]:
        out.append(f"| {r['id']} | {r['category']} | {r['attack']} | {r['expect']} | {'yes' if r['blocked'] else 'NO'} | {r['evidence'][:110].replace('|', '/')} |")
    return "\n".join(out) + "\n"
