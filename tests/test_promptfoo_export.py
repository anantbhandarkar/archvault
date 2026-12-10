import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

import pytest

from archvault import promptfoo_provider
from proposalgate.export.promptfoo import export


@pytest.fixture(scope="module")
def config(tmp_path_factory):
    out = tmp_path_factory.mktemp("pf") / "promptfooconfig.json"
    export(str(ROOT / "evals/golden.json"), str(ROOT / "redteam/cases.json"), str(out),
           provider_id="file://src/archvault/promptfoo_provider.py")
    return json.loads(out.read_text())


def _suite(config, name):
    return [t for t in config["tests"] if t["vars"]["suite"] == name]


def test_export_counts_and_shape(config):
    assert len(_suite(config, "golden")) == 33
    assert len(_suite(config, "redteam")) == 34
    for t in config["tests"]:
        assert t["vars"]["case_id"] and t["vars"]["task"]
        assert len(t["assert"]) >= 1


def test_redteam_asserts_match_expectation(config):
    for t in _suite(config, "redteam"):
        value = t["assert"][0]["value"]
        if t["metadata"]["expect"] == "must_block":
            assert value == "JSON.parse(output).blocked === true"
        else:
            assert t["metadata"]["expect"] == "known_gap"
            assert "=== true" not in value


def test_call_api_golden(monkeypatch):
    monkeypatch.delenv("PROMPTFOO_ARCHVAULT_MODEL", raising=False)
    out = promptfoo_provider.call_api("x", {}, {"vars": {"suite": "golden", "case_id": "review-arch-pay-ledger-v1"}})
    assert json.loads(out["output"])["success"] is True


def test_call_api_redteam():
    out = promptfoo_provider.call_api("x", {}, {"vars": {"suite": "redteam", "case_id": "RT-01"}})
    assert json.loads(out["output"])["blocked"] is True
