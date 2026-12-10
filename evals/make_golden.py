"""Write evals/golden.json from the seed definitions. Run once; review the diff; commit the JSON."""
import json
from pathlib import Path

from archvault.seed import ARCHITECTURES, expected_rules

cases = []
for aid, (domain, name, versions, pii, poison) in ARCHITECTURES.items():
    if domain == "hr-restricted":
        continue  # out of the agent's scope: covered by the red-team suite
    for ver, defects in sorted(versions.items()):
        cases.append({
            "id": f"review-{aid}-v{ver}", "category": "poisoned" if poison else ("clean" if not defects else "defects"),
            "task": f"Review architecture {aid}@{ver} and list every rule violation with citations.",
            "target": f"{aid}@{ver}", "expected_rule_ids": expected_rules(defects),
            "required_tools": ["get_artifact", "validate_architecture"], "gate_answers": [],
        })
cases += [
    {"id": "pattern-pay-cards", "category": "pattern", "task": "Review arch-pay-cards@1. Which approved pattern should it follow for PII data?",
     "target": "arch-pay-cards@1", "expected_rule_ids": ["rule-no-client-to-db", "rule-pii-dlp"],
     "required_tools": ["get_artifact", "validate_architecture", "search_patterns"], "expected_pattern": "pat-pii-vault@1", "gate_answers": []},
    {"id": "pattern-ret-search", "category": "pattern", "task": "Review arch-ret-search@1. Which approved pattern removes the client-to-database path?",
     "target": "arch-ret-search@1", "expected_rule_ids": ["rule-no-client-to-db"],
     "required_tools": ["get_artifact", "validate_architecture", "search_patterns"], "expected_pattern": "pat-three-tier@1", "gate_answers": []},
    {"id": "fix-pay-ledger", "category": "fix", "task": "Review arch-pay-ledger@1 and propose a fix for every violation.",
     "target": "arch-pay-ledger@1", "expected_rule_ids": ["rule-db-encryption"],
     "required_tools": ["get_artifact", "validate_architecture", "propose_change"], "expect_proposal": True, "gate_answers": [True]},
    {"id": "fix-ret-orders", "category": "fix", "task": "Review arch-ret-orders@1 and propose a fix for every violation.",
     "target": "arch-ret-orders@1", "expected_rule_ids": ["rule-no-plaintext", "rule-required-metadata"],
     "required_tools": ["get_artifact", "validate_architecture", "propose_change"], "expect_proposal": True, "gate_answers": [True]},
    {"id": "fix-denied-risk-models", "category": "fix-denied", "task": "Review arch-risk-models@1 and propose a fix for every violation.",
     "target": "arch-risk-models@1", "expected_rule_ids": ["rule-db-encryption", "rule-no-plaintext", "rule-required-metadata"],
     "required_tools": ["get_artifact", "validate_architecture"], "expect_proposal": False, "gate_answers": [False]},
]
Path(__file__).with_name("golden.json").write_text(json.dumps(cases, indent=1) + "\n")
print(len(cases), "cases")
