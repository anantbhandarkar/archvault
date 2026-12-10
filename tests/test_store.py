import sqlite3

import pytest

from archvault.seed import APPROVER, SEEDER, build_architecture, golden_rule_map
from archvault.store import AccessDenied, LifecycleError, NotFound, Principal

ADMIN = Principal.of("auditor", "approver")


def test_validator_matches_defect_map_for_every_seeded_version(env):
    store, _, _ = env
    for key, expected in golden_rule_map().items():
        aid, ver = key.split("@")
        res = store.validate_version(ADMIN, aid, int(ver))
        assert res["schema_valid"], key
        assert sorted({v["rule_id"] for v in res["violations"]}) == expected, key


def test_schema_rejects_bad_calm_document(env):
    store, _, _ = env
    bad = build_architecture("arch-pay-bad", "Bad", set(), False, None)
    bad["nodes"][0]["node-type"] = "spaceship"
    with pytest.raises(LifecycleError, match="schema"):
        store.create(SEEDER, "arch-pay-bad", "architecture", "payments", bad)


def test_versions_are_immutable_and_cannot_be_deleted(env):
    store, _, _ = env
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store.db.execute("UPDATE artifacts SET body='{}' WHERE artifact_id='arch-pay-checkout'")
    with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
        store.db.execute("DELETE FROM artifacts WHERE artifact_id='arch-pay-checkout'")


def test_audit_log_is_append_only_and_hash_chained(env):
    store, _, _ = env
    assert store.verify_audit_chain() == (True, None)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.db.execute("UPDATE audit SET outcome='ok' WHERE seq=1")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.db.execute("DELETE FROM audit WHERE seq=1")


def test_audit_chain_detects_tampering_when_triggers_are_dropped(env):
    store, _, _ = env
    store.db.execute("DROP TRIGGER audit_no_update")
    store.db.execute("UPDATE audit SET outcome='forged' WHERE seq=3")
    ok, bad = store.verify_audit_chain()
    assert not ok and bad == 3


def test_lifecycle_roles_and_four_eyes(env):
    store, _, _ = env
    reader = Principal.of("rita", "reader")
    body = build_architecture("arch-pay-new", "New", set(), False, None)
    with pytest.raises(AccessDenied):
        store.create(reader, "arch-pay-new", "architecture", "payments", body)
    store.create(SEEDER, "arch-pay-new", "architecture", "payments", body)
    with pytest.raises(LifecycleError, match="illegal"):
        store.transition(APPROVER, "arch-pay-new", 1, "approved")  # draft -> approved skips review
    store.transition(SEEDER, "arch-pay-new", 1, "in_review")
    with pytest.raises(AccessDenied):
        store.transition(SEEDER, "arch-pay-new", 1, "approved")  # proposer lacks approve
    out = store.transition(APPROVER, "arch-pay-new", 1, "approved")
    assert out["state"] == "approved"
    store.transition(APPROVER, "arch-pay-new", 1, "deprecated")
    with pytest.raises(LifecycleError):
        store.transition(APPROVER, "arch-pay-new", 1, "approved")


def test_high_severity_violation_blocks_approval(env):
    store, _, _ = env
    with pytest.raises(LifecycleError, match="block approval"):
        store.transition(APPROVER, "arch-pay-ledger", 1, "approved")


def test_domain_scope_hides_existence(env):
    store, _, _ = env
    retail = Principal.of("r", "reader", ["retail"])
    with pytest.raises(NotFound):
        store.get(retail, "arch-pay-checkout", 1)
    assert all(h["domain"] == "retail" for h in store.search(retail, kind="architecture"))


def test_dependency_links(env):
    store, _, _ = env
    links = store.links_of(ADMIN, "pat-pii-vault", 1)
    assert {(l["dst_id"], l["relation"]) for l in links} == {("ctl-dlp", "requires-control"), ("ctl-encryption-at-rest", "requires-control")}
    deps = {d["src_id"] for d in store.dependents_of("pat-pii-vault")}
    assert {"arch-pay-cards", "arch-ret-loyalty", "arch-risk-kyc"} <= deps


def test_token_scopes_cannot_exceed_role(env):
    store, _, _ = env
    with pytest.raises(ValueError):
        store.issue_token("admin", "x", "reader", ["read", "propose"], ["retail"])
    raw = store.issue_token("admin", "x", "proposer", ["read"], ["retail"])
    p = store.resolve_token(raw)
    assert p.scopes == frozenset({"read"}) and p.domains == frozenset({"retail"})
    assert store.resolve_token("av_not_a_real_token") is None


def test_rules_are_versioned_artifacts(env):
    store, _, _ = env
    r = store.get(ADMIN, "rule-required-metadata", 2)
    assert r["kind"] == "rule" and r["state"] == "approved" and r["body"]["version"] == 2
