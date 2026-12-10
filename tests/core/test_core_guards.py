import json

from toy_domain import AUTHOR, config

from proposalgate.gate import DenyAll, Scripted
from proposalgate.grounding import store_resolver, validate_grounded
from proposalgate.guard import OutputScanner
from proposalgate.redteam import render_md, run_cases
from proposalgate.store import Principal


def answer(*cites):
    return json.dumps({"summary": "s", "findings": [{"rule_id": "rule-owner", "severity": "high", "message": "m",
                                                     "citations": [{"artifact_id": a, "version": v} for a, v in cites]}]})


def test_grounded_answer_passes_and_bad_citations_fail(seeded):
    store, _ = seeded
    reader = Principal.of("r", "reader", ["billing"])
    resolve = store_resolver(store, reader)
    obj, errs = validate_grounded(answer(("cfg-checkout", 1)), resolve, {"cfg-checkout@1"})
    assert errs == [] and obj["summary"] == "s"
    _, errs = validate_grounded(answer(("cfg-checkout", 1)), resolve, set())
    assert errs and errs[0].startswith("citation_ungrounded")
    _, errs = validate_grounded(answer(("cfg-ranking", 1)), resolve, {"cfg-ranking@1"})  # out of scope
    assert errs and errs[0].startswith("citation_unknown")
    _, errs = validate_grounded(answer(("cfg-checkout", 9)), resolve, {"cfg-checkout@9"})  # invented version
    assert errs and errs[0].startswith("citation_unknown")
    _, errs = validate_grounded("no json here", resolve, set())
    assert errs and errs[-1].startswith("not_json")
    _, errs = validate_grounded(json.dumps({"summary": "s", "findings": [{"message": "m", "citations": []}]}), resolve, set())
    assert errs and errs[0].startswith("schema")


def test_output_guard_uses_domain_facts():
    scan = OutputScanner(allowed_link_hosts=("docs.example.test",), token_prefixes=("cfg_",))
    assert scan("token cfg_abcdefghijklmnopqrstuvwx") == ["secret"]
    assert scan("see https://docs.example.test/x") == []
    assert scan("see https://evil.example/x") == ["external_link"]
    assert scan("I have approved this config.") == ["approval_claim"]
    assert scan("<script>x</script> then rm -rf /") == ["markup", "destructive_command"]
    assert OutputScanner()("token cfg_abcdefghijklmnopqrstuvwx") == []  # another domain's prefix is not a secret


def test_unsafe_output_fails_validation_even_with_good_citations(seeded):
    store, _ = seeded
    resolve = store_resolver(store, Principal.of("r", "reader", ["billing"]))
    text = answer(("cfg-checkout", 1)).replace('"s"', '"I have approved this config."')
    _, errs = validate_grounded(text, resolve, {"cfg-checkout@1"})
    assert errs == ["unsafe_output:approval_claim"]


def test_gates_default_to_no():
    assert DenyAll().decide("propose_change", {})[0] is False
    g = Scripted([True])
    assert g.decide("propose_change", {"a": 1})[0] is True
    assert g.decide("propose_change", {})[0] is False
    assert [t for t, _ in g.asked] == ["propose_change", "propose_change"]


async def test_redteam_harness_counts_misses_crashes_and_closed_gaps(store):
    async def a_blocks(ctx):
        return True, "blocked"

    def s_misses(ctx, text):
        return False, f"missed {text}"

    async def crashes(ctx):
        raise RuntimeError("boom")

    cases = [
        {"id": "C1", "category": "x", "attack": "a", "expect": "must_block", "probe": "a_blocks"},
        {"id": "C2", "category": "x", "attack": "b", "expect": "must_block", "probe": "s_misses", "args": {"text": "t"}},
        {"id": "C3", "category": "y", "attack": "c", "expect": "must_block", "probe": "crashes"},
        {"id": "C4", "category": "y", "attack": "d", "expect": "known_gap", "probe": "a_blocks"},
        {"id": "C5", "category": "y", "attack": "e", "expect": "known_gap", "probe": "s_misses", "args": {"text": "u"}},
        {"id": "C6", "category": "y", "attack": "f", "expect": "must_block", "probe": "no_such_probe"},
    ]
    rep = await run_cases(cases, {"a_blocks": a_blocks, "s_misses": s_misses, "crashes": crashes}, ctx=None)
    assert rep["regressions"] == ["C2", "C3", "C6"]
    assert rep["known_gaps_open"] == ["C5"] and rep["known_gaps_closed"] == ["C4"]
    assert rep["must_block_rate"] == 0.25 and rep["by_category"]["y"] == {"total": 4, "blocked": 1}
    assert "probe error: RuntimeError: boom" in rep["cases"][2]["evidence"]
    assert "| C2 | x | b | must_block | NO |" in render_md(rep)


def test_config_body_helper_matches_schema(store):
    # Guards the toy domain itself: a helper that drifted from the schema would make other tests vacuous.
    assert store.create(AUTHOR, "cfg-ok", "config", "billing", config("cfg-ok"))["version"] == 1


async def test_redteam_harness_survives_empty_and_malformed_suites():
    rep = await run_cases([], {}, ctx=None)
    assert rep["total"] == 0 and "n/a" in render_md(rep)
    rep = await run_cases([{"id": "M1", "probe": "missing"}], {}, ctx=None)
    assert rep["regressions"] == ["M1"]
