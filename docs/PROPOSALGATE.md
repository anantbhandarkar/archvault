# Proposal Gate

Proposal Gate is a small kit for governed AI changes. An agent reads versioned assets and proposes changes through scoped MCP tools. Rule assets check every version. Only a human approver can approve. Every call goes into a hash-chained audit log. The agent's answer must cite asset versions that a tool returned in the same run.

ArchVault (FINOS CALM-style architecture artifacts) is example domain #1. It runs on the core and keeps its own tool names.

- **Intent:** Give any team one tested pattern for "an AI proposes, rules check, a human decides, everything is logged".
- **When:** An agent must change configuration, workflow templates, design documents or similar assets, and a person must own the decision.
- **Run:** `uv run proposalgate redteam --plugin archvault.plugin` (the example domain's attack suite).
- **Test:** `uv run python -m pytest -q tests/core tests/test_parity.py` and `scripts/mutation_check.sh`.

## Core and domain

The core owns the safety rules. A domain owns the facts about its assets.

| Core (`src/proposalgate/`) | What it guarantees |
|---|---|
| `store.py` | Immutable versions, no deletes, roles and scopes, domain scope (a hidden version looks missing, also to a transition, and links to hidden assets are not returned), four-eyes approval, blocking violations and schema-invalid bodies stop approval, the rule check and the state change run in one write transaction, only an all-domain approver can approve or deprecate a rule, an approved rule replaces only the bundled rule with the same id, stale bases rejected inside the write transaction, hash-chained append-only audit, hashed tokens with revoke. |
| `domain.py` | The `Domain` object: asset kinds and schemas, rule checks, the kinds that rules gate, bundled rules, search text, token prefix. |
| `rules.py` | Rules are versioned JSON assets. A rule kind names a check function. An unknown rule kind is an error, never a pass. |
| `mcp.py` | Scoped read/propose MCP surface. No approve tool. One audit row and one span per call, also when a tool crashes (outcome `error`). `field_setter` is a safe default operation set. |
| `guard.py` | Input quarantine for text that looks like instructions. Output scan for approval claims, secrets (with the domain's token prefix), markup, unknown links, destructive commands. |
| `gate.py` | Human approval gate for the agent loop: `DenyAll` (default), `Scripted` (tests), `ConsolePrompt` (demo). |
| `grounding.py` | Grounded-output validator: JSON shape, citation exists and is in scope, citation was returned by a tool in this run. |
| `redteam.py`, `drift.py`, `cli.py` | Red-team harness (must_block and known_gap), drift report, and the `proposalgate` command line. |
| `export/promptfoo.py` | Writes a promptfoo config (JSON) for a golden set and a red-team suite. |

| Domain (ArchVault example) | File |
|---|---|
| CALM schema subset, pattern, control, evidence and rule kinds | `src/archvault/validation.py` (`CALM_DOMAIN`) |
| CALM rule checks (controls, protocols, connections, metadata, references) | `src/archvault/rules.py` |
| Tool names, CALM operations for `propose_change`, review prompt | `src/archvault/mcp_server.py` |
| Token prefix `av_`, allowed link host `archvault.local` | `src/archvault/guard.py` |
| ADK plan-and-execute agent and scripted models | `src/archvault/agent/` |
| Golden set scoring, red-team probes, CLI plugin, promptfoo provider | `evals.py`, `redteam.py`, `plugin.py`, `promptfoo_provider.py` |

## Add a domain

1. Write a JSON Schema for each asset kind.
2. Write a check function for each new rule kind. The function takes `(rule, body)` and yields `(message, json_path)`.
3. Make a `Domain`. Name the kinds that rules gate, and give a token prefix.
4. Make a `Store(path, domain)` and issue scoped tokens.
5. Serve `proposalgate.mcp.build_server(store, principal, apply_ops=field_setter({...}))`.

`tests/core/toy_domain.py` is a complete example: a feature-config domain with a `max_value` rule kind.

## Commands

```bash
uv run proposalgate audit --db archvault.db                 # exit 1 if the hash chain is broken
uv run proposalgate drift --db reports/metrics.db           # exit 1 if a drop is flagged
uv run proposalgate redteam --plugin archvault.plugin       # exit 1 on any must_block miss
uv run proposalgate eval --plugin archvault.plugin --model scripted/reference
uv run proposalgate export-promptfoo --plugin archvault.plugin --out promptfooconfig.json
```

## promptfoo

The export writes 67 tests: 33 golden cases and 34 red-team cases. The provider `src/archvault/promptfoo_provider.py` runs each case through the same scoring code as pytest. The default model is `scripted/reference`, so a run costs nothing. Set `PROMPTFOO_ARCHVAULT_MODEL` to use another model. A `known_gap` red-team case is reported but does not fail.

promptfoo is not installed in this repository. The export was tested with pytest only.

## Limits

- The core is extracted from one domain and tested with one toy domain. A second real domain (a Loopforge workflow template) is week 3-4 work.
- The ADK agent adapter stays in the ArchVault example. The core gate classes are framework-neutral, but there is no ADK adapter in the core yet.
- Rules run as Python check functions. An OPA or Cedar rule backend is week 3-4 work.
- The CALM schema is the hand-written subset. The official FINOS CALM schema needs an owner decision before download.

## Review 2026-12-10 (ChatGPT, Gemini, own probes)

Fixed, each with a test in `tests/core/test_core_review_fixes.py` that failed on the old code: one approved rule switched off all bundled rules; a parallel approve and reject could both succeed; a rule could land between the rule check and the approval; a one-domain approver could deprecate a rule; a transition showed that a hidden version exists; a schema-invalid stored body skipped the rules at approval; links showed ids of hidden assets; dict keys and the rationale were not quarantined; `https://allowed.host.evil.com` passed the link check; a probe that returned `"no"` counted as blocked; an `expect` typo hid a miss; a comma in a domain name widened a token.

Open (recorded, not fixed):

| Finding | Why it stays open |
|---|---|
| The audit row is written after the change commits, not in the same transaction | Needs `audit()` to join an open transaction. A crash between the two leaves a change without its row. |
| The audit hash does not cover `seq`, and nothing outside the database anchors the chain head | A cut of the newest rows is not detected. Fix: hash `seq`, and publish the chain head outside the database. Changes the hash format. |
| `issue_token` and `revoke_token` do not check that the caller is an admin | Operator API, not reachable from MCP. A deployment must not expose it. |
| `create` shows that an id exists in another domain ("keep the kind and domain") | Ids are one global name space. Fix needs per-domain ids. |
| The output scanner is regex, so "The proposal is approved." passes | Defense in depth only. The real control: no approve tool, and approval state comes from the store. |
| A `ValueError` from a bug is audited as `rejected`, not `error` | Needs own exception classes for expected rejections. |
