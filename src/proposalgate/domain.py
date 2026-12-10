"""A Domain tells the core what the assets are. The core owns the safety rules.

The core decides: versions are immutable, every call is audited, a proposer cannot approve,
an author cannot approve their own version, and blocking rule violations stop approval.
The domain decides: which asset kinds exist, how a body is checked, which kinds approval
checks against the rules, and which text a search looks at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from jsonschema import Draft202012Validator

from .rules import CHECKS as _NO_CHECKS
from .rules import run_rules

# Every domain stores its rules as assets of kind "rule", so a finding can cite rule-id@version.
RULE_KIND = "rule"
RULE_SCHEMA: dict = {
    "type": "object",
    "required": ["unique-id", "version", "name", "severity", "kind", "params"],
    "properties": {"severity": {"enum": ["low", "medium", "high", "critical"]}},
}
BLOCKING_SEVERITIES = frozenset({"high", "critical"})


def schema_errors(schema: dict, body: Any) -> list[dict]:
    v = Draft202012Validator(schema)
    return [
        {"path": "/" + "/".join(str(p) for p in e.absolute_path), "message": e.message[:300]}
        for e in sorted(v.iter_errors(body), key=lambda e: list(e.absolute_path))
    ]


def _default_search_text(body: dict) -> str:
    return " ".join([body.get("name", ""), body.get("description", ""), " ".join(body.get("tags", []))])


@dataclass(frozen=True)
class Domain:
    """Describe one asset domain.

    schemas: asset kind -> JSON Schema. Add RULE_KIND if the domain keeps rule assets.
    checks: rule kind -> check function (rule, body) -> iterable of (message, path).
    rule_checked_kinds: asset kinds that the rules run on. Approval of these kinds is blocked
        when a violation has a blocking severity.
    """

    name: str
    schemas: dict[str, dict]
    checks: dict[str, Callable] = field(default_factory=lambda: dict(_NO_CHECKS))
    rule_checked_kinds: frozenset[str] = frozenset()
    bundled_rules: Callable[[], list[dict]] = list
    search_text: Callable[[dict], str] = _default_search_text
    token_prefix: str = "pg_"
    blocking_severities: frozenset[str] = BLOCKING_SEVERITIES

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(self.schemas)

    def schema_for(self, kind: str) -> dict:
        if kind not in self.schemas:
            raise ValueError(f"unknown artifact kind {kind!r}")
        return self.schemas[kind]

    def validate(self, kind: str, body: Any, rules: list[dict]) -> dict:
        """JSON Schema first, then the rules (only for rule-checked kinds with a valid body)."""
        errs = schema_errors(self.schema_for(kind), body)
        violations: list[dict] = []
        if kind in self.rule_checked_kinds and not errs:
            violations = [v.as_dict() for v in run_rules(body, rules, self.checks)]
        return {"schema_valid": not errs, "schema_errors": errs, "violations": violations,
                "valid": not errs and not violations}

    def blocking(self, violations: list[dict]) -> list[dict]:
        return [v for v in violations if v["severity"] in self.blocking_severities]
