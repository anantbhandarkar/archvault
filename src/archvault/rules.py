"""Constraint rules as versioned assets.

Each rule is a JSON file `<unique-id>.v<version>.json`. The store also keeps every
rule as an artifact of kind "rule", so a finding can cite `rule-id@version`.
The CALM checks below plug into the Proposal Gate rule engine (proposalgate.rules). A new rule kind needs code;
a new rule of an existing kind needs only a new JSON file.
"""

from __future__ import annotations

from typing import Any, Callable

from proposalgate.rules import Violation, load_rule_files
from proposalgate.rules import run_rules as _run_rules

__all__ = ["CHECKS", "Violation", "load_bundled_rules", "run_rules"]


def load_bundled_rules() -> list[dict[str, Any]]:
    return load_rule_files("archvault.rule_assets")


def _nodes(body: dict) -> dict[str, dict]:
    return {n.get("unique-id"): n for n in body.get("nodes", [])}


def _requirement_urls(controls: dict | None) -> set[str]:
    urls: set[str] = set()
    for c in (controls or {}).values():
        for r in c.get("requirements", []):
            urls.add(r.get("requirement-url", ""))
    return urls


def _connects(body: dict):
    for i, rel in enumerate(body.get("relationships", [])):
        c = rel.get("relationship-type", {}).get("connects")
        if c:
            yield i, rel, c["source"]["node"], c["destination"]["node"]


def _check_node_requires_control(rule, body):
    p = rule["params"]
    want = p["requirement-url"]
    when = p.get("when-metadata", {})
    arch_urls = _requirement_urls(body.get("controls"))
    for i, n in enumerate(body.get("nodes", [])):
        if n.get("node-type") not in p["node-types"]:
            continue
        md = n.get("metadata", {})
        if any(md.get(k) != v for k, v in when.items()):
            continue
        if want not in _requirement_urls(n.get("controls")) | arch_urls:
            yield f"node '{n['unique-id']}' lacks control {want}", f"/nodes/{i}"


def _check_forbidden_protocol(rule, body):
    bad = set(rule["params"]["protocols"])
    for i, rel in enumerate(body.get("relationships", [])):
        if rel.get("protocol") in bad:
            yield f"relationship '{rel['unique-id']}' uses {rel['protocol']}", f"/relationships/{i}/protocol"


def _check_forbidden_connection(rule, body):
    p = rule["params"]
    nodes = _nodes(body)
    for i, rel, src, dst in _connects(body):
        s, d = nodes.get(src), nodes.get(dst)
        if s and d and s["node-type"] in p["source-types"] and d["node-type"] in p["destination-types"]:
            yield f"'{src}' ({s['node-type']}) connects straight to '{dst}' ({d['node-type']})", f"/relationships/{i}"


def _check_required_metadata(rule, body):
    md = body.get("metadata", {})
    for f in rule["params"]["fields"]:
        if not md.get(f):
            yield f"metadata field '{f}' is missing", f"/metadata/{f}"


def _check_referential_integrity(rule, body):
    nodes = _nodes(body)
    for i, rel in enumerate(body.get("relationships", [])):
        rt = rel.get("relationship-type", {})
        refs: list[str] = []
        if "connects" in rt:
            refs = [rt["connects"]["source"]["node"], rt["connects"]["destination"]["node"]]
        elif "interacts" in rt:
            refs = [rt["interacts"]["actor"], *rt["interacts"]["nodes"]]
        else:
            for k in ("deployed-in", "composed-of"):
                if k in rt:
                    refs = [rt[k]["container"], *rt[k]["nodes"]]
        for r in refs:
            if r not in nodes:
                yield f"relationship '{rel['unique-id']}' references unknown node '{r}'", f"/relationships/{i}"


CHECKS: dict[str, Callable] = {
    "node_requires_control": _check_node_requires_control,
    "forbidden_protocol": _check_forbidden_protocol,
    "forbidden_connection": _check_forbidden_connection,
    "required_metadata": _check_required_metadata,
    "referential_integrity": _check_referential_integrity,
}


def run_rules(body: dict, rules: list[dict]) -> list[Violation]:
    return _run_rules(body, rules, CHECKS)
