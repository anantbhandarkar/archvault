import pytest
from toy_domain import ADMIN, APPROVER, AUTHOR, CONFIG_DOMAIN, config

from proposalgate.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "core.db"), CONFIG_DOMAIN)


@pytest.fixture
def seeded(store):
    """One approved config per domain, plus tokens. Returns (store, tokens)."""
    for uid, dom in (("cfg-checkout", "billing"), ("cfg-ranking", "search")):
        store.create(AUTHOR, uid, "config", dom, config(uid))
        store.transition(AUTHOR, uid, 1, "in_review")
        store.transition(APPROVER, uid, 1, "approved")
    tokens = {
        "agent": store.issue_token(ADMIN, "config-agent", "proposer", ["read", "propose"], ["billing"]),
        "reader": store.issue_token(ADMIN, "config-reader", "reader", ["read"], ["billing"]),
    }
    return store, tokens
