"""Validate the agent's final answer: JSON shape, grounded citations, and safe text.

The checks live in proposalgate.grounding. ArchVault passes its own output scanner.
"""

from __future__ import annotations

from proposalgate.grounding import ANSWER_SCHEMA, extract_json, store_resolver, validate_grounded

from ..guard import scan_output
from ..store import Principal, Store

__all__ = ["REVIEW_SCHEMA", "extract_json", "validate_review"]

REVIEW_SCHEMA = ANSWER_SCHEMA


def validate_review(text: str, store: Store, principal: Principal, retrieved: set[str]) -> tuple[dict | None, list[str]]:
    """Return (parsed answer or None, list of error strings). No errors means the answer passed."""
    return validate_grounded(text, store_resolver(store, principal), retrieved, REVIEW_SCHEMA, scan_output)
