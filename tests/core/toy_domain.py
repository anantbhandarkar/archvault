"""A toy domain for the core tests: feature-config assets, not CALM.

If the core still depended on a CALM fact, these tests would break. The shape copies the
Loopforge config gate (the first in-house user): flags, a retry limit, an owner.
"""

from proposalgate.domain import RULE_SCHEMA, Domain
from proposalgate.rules import CHECKS
from proposalgate.store import Principal, Store

CONFIG_SCHEMA = {
    "type": "object",
    "required": ["unique-id", "name", "flags", "max_retries"],
    "properties": {
        "unique-id": {"type": "string"}, "name": {"type": "string"}, "description": {"type": "string"},
        "flags": {"type": "object", "additionalProperties": {"type": "boolean"}},
        "max_retries": {"type": "integer", "minimum": 0},
        "owner": {"type": "string"},
    },
}


def _check_max_value(rule, body):
    p = rule["params"]
    if body.get(p["field"], 0) > p["max"]:
        yield f"{p['field']} is {body[p['field']]}, above {p['max']}", f"/{p['field']}"


RULES = [
    {"unique-id": "rule-owner", "version": 1, "name": "Owner required", "severity": "high",
     "kind": "required_fields", "params": {"fields": ["owner"]}},
    {"unique-id": "rule-retries", "version": 1, "name": "Retry limit", "severity": "medium",
     "kind": "max_value", "params": {"field": "max_retries", "max": 5}},
]

CONFIG_DOMAIN = Domain(
    name="feature-config",
    schemas={"config": CONFIG_SCHEMA, "rule": RULE_SCHEMA},
    checks={**CHECKS, "max_value": _check_max_value},
    rule_checked_kinds=frozenset({"config"}),
    bundled_rules=lambda: [dict(r) for r in RULES],
    token_prefix="cfg_",
)

AUTHOR = Principal.of("dev-a", "proposer", ["billing", "search"])
APPROVER = Principal.of("lead-b", "approver", ["billing", "search"])
ADMIN = "admin"


def config(uid: str, owner: str | None = "team-billing", retries: int = 3, description: str = "") -> dict:
    body = {"unique-id": uid, "name": f"Config {uid}", "flags": {"new_checkout": False}, "max_retries": retries,
            "description": description}
    if owner is not None:
        body["owner"] = owner
    return body
