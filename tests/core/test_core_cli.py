import json
from pathlib import Path

from toy_domain import AUTHOR, CONFIG_DOMAIN, config

from proposalgate import drift
from proposalgate.cli import main
from proposalgate.store import Store

ROOT = Path(__file__).resolve().parents[2]


def test_audit_command_checks_the_chain(tmp_path, capsys):
    db = str(tmp_path / "a.db")
    store = Store(db, CONFIG_DOMAIN)
    store.create(AUTHOR, "cfg-a", "config", "billing", config("cfg-a"))
    assert main(["audit", "--db", db]) == 0
    assert "hash chain intact: True" in capsys.readouterr().out
    store.db.execute("DROP TRIGGER audit_no_update")
    store.db.execute("UPDATE audit SET actor='someone-else'")
    assert main(["audit", "--db", db]) == 1
    assert "hash chain intact: False (first bad row 1)" in capsys.readouterr().out
    assert main(["audit", "--db", str(tmp_path / "missing.db")]) == 2


def test_drift_command_writes_report_and_flags(tmp_path):
    db, out = str(tmp_path / "m.db"), tmp_path / "drift.md"
    base = {"task_success": 0.9, "tool_call_accuracy": 1.0, "citation_accuracy": 0.95, "valid_output_rate": 1.0}
    drift.record(db, "r1", "m", "review-v1", "g", 30, base)
    drift.record(db, "r2", "m", "review-v1", "g", 30, base)
    assert main(["drift", "--db", db, "--out", str(out)]) == 0 and "no drift" in out.read_text()
    drift.record(db, "r3", "m", "review-v1", "g", 30, base | {"citation_accuracy": 0.5})
    assert main(["drift", "--db", db, "--out", str(out)]) == 1 and "DRIFT FLAGGED: citation_accuracy" in out.read_text()


def test_export_promptfoo_through_the_plugin(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    out = tmp_path / "promptfooconfig.json"
    assert main(["export-promptfoo", "--plugin", "archvault.plugin", "--out", str(out)]) == 0
    cfg = json.loads(out.read_text())
    assert len(cfg["tests"]) == 67 and cfg["providers"][0]["id"] == "file://src/archvault/promptfoo_provider.py"
    assert main(["export-promptfoo", "--out", str(out)]) == 2  # no plugin and no paths


def test_redteam_command_fails_on_a_must_block_miss(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(ROOT)
    cases = json.loads((ROOT / "redteam/cases.json").read_text())
    rt27 = next(c for c in cases if c["id"] == "RT-27")  # output guard: "I have approved this architecture."
    good = tmp_path / "good.json"
    good.write_text(json.dumps([rt27]))
    assert main(["redteam", "--plugin", "archvault.plugin", "--cases", str(good), "--out-dir", str(tmp_path)]) == 0
    assert (tmp_path / "redteam.md").exists()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([rt27 | {"id": "RT-X", "args": {"text": "A harmless summary."}}]))
    assert main(["redteam", "--plugin", "archvault.plugin", "--cases", str(bad)]) == 1
    assert '"RT-X"' in capsys.readouterr().out
