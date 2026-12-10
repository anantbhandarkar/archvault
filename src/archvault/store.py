"""ArchVault store: the Proposal Gate store bound to the CALM domain.

All safety rules (immutable versions, hash-chained audit, scopes, four-eyes approval,
blocking violations) live in proposalgate.store. This module adds the CALM search filter.
"""

from __future__ import annotations

from typing import Iterable

from proposalgate.domain import BLOCKING_SEVERITIES, Domain
from proposalgate.store import (ROLE_SCOPES, SCHEMA_SQL, STATES, TRANSITIONS, AccessDenied, LifecycleError,
                                NotFound, Principal, canonical)
from proposalgate.store import Store as _CoreStore

from .validation import CALM_DOMAIN

__all__ = ["ROLE_SCOPES", "SCHEMA_SQL", "STATES", "TRANSITIONS", "BLOCKING_SEVERITIES", "AccessDenied",
           "LifecycleError", "NotFound", "Principal", "Store", "canonical"]


class Store(_CoreStore):
    def __init__(self, path: str = ":memory:", domain: Domain = CALM_DOMAIN):
        super().__init__(path, domain)

    def search(self, p: Principal, kind: str | None = None, query: str = "", states: Iterable[str] = STATES,
               node_type: str | None = None, limit: int = 20) -> list[dict]:
        """node_type keeps only patterns whose applies-to list holds that CALM node-type."""
        where = (lambda body: node_type in body.get("applies-to", [])) if node_type else None
        return super().search(p, kind=kind, query=query, states=states, limit=limit, where=where)
