"""Rule engine: rules are versioned JSON assets; checks are code.

A rule is {"unique-id", "version", "name", "severity", "kind", "params"}. The rule "kind"
names a check function. A new rule of an existing kind needs only a new JSON asset.
A new rule kind needs a new check function, registered in the domain's `checks`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from typing import Any, Callable, Iterable


@dataclass(frozen=True)
class Violation:
    rule_id: str
    rule_version: int
    severity: str
    message: str
    path: str

    def as_dict(self) -> dict[str, Any]:
        return {"rule_id": self.rule_id, "rule_version": self.rule_version, "severity": self.severity,
                "message": self.message, "path": self.path}


def _check_required_fields(rule: dict, body: dict) -> Iterable[tuple[str, str]]:
    """Domain-neutral check: every listed top-level field must be present and non-empty."""
    for f in rule["params"]["fields"]:
        if not body.get(f):
            yield f"field '{f}' is missing", f"/{f}"


# Checks that every domain gets. Domains add their own on top.
CHECKS: dict[str, Callable] = {"required_fields": _check_required_fields}


def load_rule_files(package: str) -> list[dict[str, Any]]:
    """Load every *.json rule file in a package directory, sorted by file name."""
    out = []
    for f in sorted(resources.files(package).iterdir(), key=lambda f: f.name):
        if f.name.endswith(".json"):
            out.append(json.loads(f.read_text()))
    return out


def run_rules(body: dict, rules: list[dict], checks: dict[str, Callable] | None = None) -> list[Violation]:
    checks = CHECKS if checks is None else checks
    out: list[Violation] = []
    for rule in rules:
        check = checks.get(rule["kind"])
        if check is None:
            raise ValueError(f"unknown rule kind {rule['kind']!r} in {rule['unique-id']}")
        for msg, path in check(rule, body):
            out.append(Violation(rule["unique-id"], rule["version"], rule["severity"], msg, path))
    return out
