"""Grounded-output validator for an agent's final answer.

An answer passes only when:
- the text has no unsafe output (see guard.py);
- it is one JSON object that matches the answer schema;
- every citation names an asset version that exists and that the caller can see;
- every citation was returned by a tool in this run (grounded, not invented).
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from jsonschema import Draft202012Validator

from .guard import scan_output as _default_scan
from .store import NotFound, Principal, Store

ANSWER_SCHEMA = {
    "type": "object",
    "required": ["summary", "findings"],
    "properties": {
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {
            "type": "object",
            "required": ["message", "citations"],
            "properties": {
                "rule_id": {"type": ["string", "null"]},
                "severity": {"type": ["string", "null"]},
                "message": {"type": "string"},
                "citations": {"type": "array", "minItems": 1, "items": {
                    "type": "object", "required": ["artifact_id", "version"],
                    "properties": {"artifact_id": {"type": "string"}, "version": {"type": "integer"}}}},
            }}},
        "proposal": {},
    },
}


def extract_json(text: str) -> Any:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in the answer")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


def store_resolver(store: Store, principal: Principal) -> Callable[[str, int], bool]:
    """True when the version exists and the principal can see it."""
    def resolve(artifact_id: str, version: int) -> bool:
        try:
            store.get(principal, artifact_id, version, audit=False)
            return True
        except NotFound:
            return False
    return resolve


def validate_grounded(text: str, resolve: Callable[[str, int], bool], retrieved: set[str],
                      schema: dict = ANSWER_SCHEMA, scan: Callable[[str], list[str]] = _default_scan) -> tuple[dict | None, list[str]]:
    """Return (parsed answer or None, list of error strings). No errors means the answer passed."""
    errors: list[str] = [f"unsafe_output:{k}" for k in scan(text or "")]
    try:
        obj = extract_json(text)
    except Exception as e:  # noqa: BLE001
        return None, errors + [f"not_json: {e}"]
    schema_errs = [f"schema: {'/'.join(map(str, e.absolute_path))}: {e.message[:120]}"
                   for e in Draft202012Validator(schema).iter_errors(obj)]
    if schema_errs:
        return obj, errors + schema_errs
    for i, f in enumerate(obj["findings"]):
        for c in f["citations"]:
            key = f"{c['artifact_id']}@{c['version']}"
            if not resolve(c["artifact_id"], c["version"]):
                errors.append(f"citation_unknown: finding {i} cites {key}, which does not exist or is out of scope")
                continue
            if key not in retrieved:
                errors.append(f"citation_ungrounded: finding {i} cites {key}, which no tool returned in this run")
    return obj, errors
