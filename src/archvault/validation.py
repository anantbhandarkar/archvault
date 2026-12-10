"""Validate an artifact body: JSON Schema first, then constraint rules (architectures only).

This module defines the CALM domain for Proposal Gate: the asset kinds, their schemas,
the CALM rule checks and the rules that ship with ArchVault.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from proposalgate.domain import RULE_SCHEMA, Domain
from proposalgate.domain import schema_errors as _schema_errors

from .rules import CHECKS, load_bundled_rules

KINDS = ("architecture", "pattern", "control", "evidence", "rule")

_SIMPLE = {
    "pattern": {
        "type": "object",
        "required": ["unique-id", "name", "description", "applies-to", "required-controls"],
        "properties": {
            "unique-id": {"type": "string"}, "name": {"type": "string"}, "description": {"type": "string"},
            "applies-to": {"type": "array", "items": {"type": "string"}},
            "required-controls": {"type": "array", "items": {"type": "string"}},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
    },
    "control": {
        "type": "object",
        "required": ["unique-id", "name", "description", "requirement-url", "category"],
        "properties": {"requirement-url": {"type": "string", "pattern": "^archvault://controls/"}},
    },
    "evidence": {
        "type": "object",
        "required": ["unique-id", "control-ref", "architecture-ref", "status", "collected-at", "summary"],
        "properties": {"status": {"enum": ["pass", "fail"]}},
    },
    "rule": RULE_SCHEMA,
}


@lru_cache
def calm_schema() -> dict:
    return json.loads(resources.files("archvault.schemas").joinpath("calm-core.schema.json").read_text())


CALM_DOMAIN = Domain(
    name="archvault-calm",
    schemas={"architecture": calm_schema(), **_SIMPLE},
    checks=CHECKS,
    rule_checked_kinds=frozenset({"architecture"}),
    bundled_rules=load_bundled_rules,
    token_prefix="av_",
)
assert CALM_DOMAIN.kinds == KINDS


def schema_for(kind: str) -> dict:
    return CALM_DOMAIN.schema_for(kind)


def schema_errors(kind: str, body: Any) -> list[dict]:
    return _schema_errors(schema_for(kind), body)


def validate(kind: str, body: Any, rules: list[dict]) -> dict:
    return CALM_DOMAIN.validate(kind, body, rules)
