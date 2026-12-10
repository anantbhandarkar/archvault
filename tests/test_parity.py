"""ArchVault must run on the Proposal Gate core, not on a second copy of it (one rule, one function)."""

import proposalgate.drift
import proposalgate.gate
import proposalgate.guard
import proposalgate.rules
import proposalgate.store

from archvault import drift, guard, rules, store
from archvault.agent import gate, output
from archvault.validation import CALM_DOMAIN


def test_archvault_store_is_the_core_store_on_the_calm_domain(tmp_path):
    s = store.Store(str(tmp_path / "p.db"))
    assert isinstance(s, proposalgate.store.Store) and s.domain is CALM_DOMAIN
    assert store.AccessDenied is proposalgate.store.AccessDenied
    assert store.Principal is proposalgate.store.Principal
    assert isinstance(s.copy_to(str(tmp_path / "q.db")), store.Store)


def test_guards_gates_rules_and_drift_come_from_the_core():
    assert guard.quarantine is proposalgate.guard.quarantine
    assert guard.PLACEHOLDER == proposalgate.guard.PLACEHOLDER
    assert isinstance(guard.scan_output, proposalgate.guard.OutputScanner)
    assert gate.Scripted is proposalgate.gate.Scripted and gate.DenyAll is proposalgate.gate.DenyAll
    assert rules.Violation is proposalgate.rules.Violation
    assert drift.report is proposalgate.drift.report
    assert output.extract_json.__module__ == "proposalgate.grounding"


def test_archvault_output_guard_keeps_its_own_facts():
    assert guard.scan_output("token av_abcdefghijklmnopqrstuv") == ["secret"]
    assert guard.scan_output("see https://archvault.local/a/1") == []
    assert guard.scan_output("see https://evil.example/x") == ["external_link"]
