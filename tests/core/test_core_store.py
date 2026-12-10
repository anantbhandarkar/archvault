import sqlite3

import pytest
from toy_domain import ADMIN, APPROVER, AUTHOR, CONFIG_DOMAIN, config

from proposalgate.store import AccessDenied, LifecycleError, NotFound, Principal, Store


def test_store_needs_a_domain(tmp_path):
    with pytest.raises(ValueError):
        Store(str(tmp_path / "x.db"))


def test_versions_are_immutable_and_cannot_be_deleted(store):
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store.db.execute("UPDATE artifacts SET body='{}' WHERE artifact_id='cfg-a'")
    with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
        store.db.execute("DELETE FROM artifacts WHERE artifact_id='cfg-a'")
    v2 = store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a", retries=4))
    assert v2["version"] == 2 and v2["based_on"] == 1
    assert store.get(AUTHOR, "cfg-a", 1)["body"]["max_retries"] == 3


def test_audit_log_is_append_only_and_hash_chained(store):
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    store.get(AUTHOR, "cfg-a")
    assert store.verify_audit_chain() == (True, None)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.db.execute("UPDATE audit SET outcome='ok' WHERE seq=1")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.db.execute("DELETE FROM audit WHERE seq=1")
    # An attacker with file access drops the trigger and edits a row: the chain shows it.
    store.db.execute("DROP TRIGGER audit_no_update")
    store.db.execute("UPDATE audit SET detail='{}' WHERE seq=1")
    assert store.verify_audit_chain() == (False, 1)


def test_only_a_second_person_with_approve_scope_can_approve(store):
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    store.transition(AUTHOR, "cfg-a", 1, "in_review")
    with pytest.raises(AccessDenied, match="lacks scope 'approve'"):
        store.transition(AUTHOR, "cfg-a", 1, "approved")
    self_author = Principal.of("dev-a", "approver", ["billing"])  # same name as the author
    with pytest.raises(AccessDenied, match="author"):
        store.transition(self_author, "cfg-a", 1, "approved")
    assert store.transition(APPROVER, "cfg-a", 1, "approved")["state"] == "approved"
    denied = [r for r in store.audit_rows("artifact.approved") if r["outcome"] == "denied"]
    assert len(denied) == 2
    with pytest.raises(LifecycleError, match="illegal transition"):
        store.transition(APPROVER, "cfg-a", 1, "in_review")


def test_blocking_violation_stops_approval_but_a_medium_one_does_not(store):
    store.create(AUTHOR, "cfg-no-owner", "config", "billing", config("cfg-no-owner", owner=None))
    store.transition(AUTHOR, "cfg-no-owner", 1, "in_review")
    with pytest.raises(LifecycleError, match="block approval"):
        store.transition(APPROVER, "cfg-no-owner", 1, "approved")
    assert store.audit_rows("artifact.approved")[-1]["detail"] == {"blocking": ["rule-owner"]}

    store.create(AUTHOR, "cfg-retry", "config", "billing", config("cfg-retry", retries=9))
    v = store.validate_version(AUTHOR, "cfg-retry", 1)
    assert [x["rule_id"] for x in v["violations"]] == ["rule-retries"] and not v["valid"]
    store.transition(AUTHOR, "cfg-retry", 1, "in_review")
    assert store.transition(APPROVER, "cfg-retry", 1, "approved")["state"] == "approved"


def test_schema_errors_reject_a_version(store):
    with pytest.raises(LifecycleError, match="schema errors"):
        store.create(AUTHOR, "cfg-bad", "config", "billing", {"unique-id": "cfg-bad", "name": "x", "flags": {"a": "yes"}, "max_retries": 1})
    with pytest.raises(ValueError, match="unknown kind"):
        store.create(AUTHOR, "x", "architecture", "billing", {})
    assert store.audit_rows("artifact.create")[-1]["outcome"] == "rejected"


def test_domain_scope_hides_existence(seeded):
    store, _ = seeded
    billing_reader = Principal.of("r", "reader", ["billing"])
    with pytest.raises(NotFound) as hidden:
        store.get(billing_reader, "cfg-ranking", 1)
    with pytest.raises(NotFound) as missing:
        store.get(billing_reader, "cfg-nothing", 1)
    assert str(hidden.value) == "cfg-ranking@1 not found"
    assert str(missing.value) == "cfg-nothing@1 not found"
    assert [a["artifact_id"] for a in store.search(billing_reader, query="config")] == ["cfg-checkout"]
    with pytest.raises(AccessDenied):
        store.create(Principal.of("p", "proposer", ["billing"]), "cfg-x", "config", "search", config("cfg-x"))


def test_tokens_use_the_domain_prefix_and_can_be_revoked(seeded):
    store, tokens = seeded
    assert tokens["agent"].startswith("cfg_")
    agent = store.resolve_token(tokens["agent"])
    assert agent.scopes == frozenset({"read", "propose"}) and agent.domains == frozenset({"billing"})
    with pytest.raises(ValueError, match="exceed role"):
        store.issue_token(ADMIN, "x", "reader", ["read", "approve"], ["billing"])
    assert store.revoke_token(ADMIN, tokens["reader"]) is True
    assert store.resolve_token(tokens["reader"]) is None
    assert store.resolve_token("cfg_not-a-token") is None and store.resolve_token(None) is None
    # The raw token is never stored, only its hash.
    assert store.db.execute("SELECT COUNT(*) FROM tokens WHERE token_sha256=?", (tokens["agent"],)).fetchone()[0] == 0


def test_an_approved_rule_replaces_only_the_bundled_rule_with_its_id(store):
    assert {r["unique-id"] for r in store.active_rules()} == {"rule-owner", "rule-retries"}
    looser = {"unique-id": "rule-retries", "version": 2, "name": "Retry limit", "severity": "medium",
              "kind": "max_value", "params": {"field": "max_retries", "max": 20}}
    store.create(AUTHOR, "rule-retries", "rule", "billing", looser)
    store.transition(AUTHOR, "rule-retries", 1, "in_review")
    # Rules apply to every domain, so an approver for some domains only cannot approve one.
    with pytest.raises(AccessDenied, match="all domains"):
        store.transition(APPROVER, "rule-retries", 1, "approved")
    store.transition(Principal.of("chief", "approver"), "rule-retries", 1, "approved")
    by_id = {r["unique-id"]: r for r in store.active_rules()}
    assert by_id["rule-retries"] == looser and "rule-owner" in by_id  # the other bundled rule stays on
    store.create(AUTHOR, "cfg-retry", "config", "billing", config("cfg-retry", retries=9, owner=None))
    assert [v["rule_id"] for v in store.validate_version(AUTHOR, "cfg-retry", 1)["violations"]] == ["rule-owner"]


def test_unknown_rule_kind_is_an_error_not_a_pass():
    with pytest.raises(ValueError, match="unknown rule kind"):
        CONFIG_DOMAIN.validate("config", config("c"), [{"unique-id": "r", "version": 1, "severity": "high",
                                                        "kind": "no_such_check", "params": {}}])


def test_search_where_filter_and_states(seeded):
    store, _ = seeded
    store.create(AUTHOR, "cfg-draft", "config", "billing", config("cfg-draft"))
    ids = [a["artifact_id"] for a in store.search(APPROVER, kind="config", states=("approved",))]
    assert ids == ["cfg-checkout", "cfg-ranking"]
    ids = [a["artifact_id"] for a in store.search(APPROVER, kind="config", where=lambda b: "owner" in b and b["max_retries"] < 3)]
    assert ids == []


def test_stale_base_is_checked_inside_the_write(store):
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a", retries=4), expect_latest=1)
    with pytest.raises(LifecycleError, match="stale"):
        store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a", retries=1), expect_latest=1)
    assert [v["version"] for v in store.versions(APPROVER, "cfg-a")] == [1, 2]


def test_writes_and_transitions_respect_scope_and_domain(store):
    reader = Principal.of("r", "reader", ["billing"])
    with pytest.raises(AccessDenied, match="lacks scope 'propose'"):
        store.create(reader, "cfg-a", "config", "billing", config("cfg-a"))
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    with pytest.raises(LifecycleError, match="keep the kind and domain"):
        store.create(AUTHOR, "cfg-a", "config", "search", config("cfg-a"))
    store.transition(AUTHOR, "cfg-a", 1, "in_review")
    with pytest.raises(NotFound):  # a hidden version looks missing, also to a transition
        store.transition(Principal.of("other", "approver", ["search"]), "cfg-a", 1, "approved")
    assert store.versions(Principal.of("s", "reader", ["search"]), "cfg-a") == []
