# ArchVault

A governed store for FINOS CALM-style architecture artifacts. It has a custom MCP server, a Google ADK review agent with a human approval gate, a golden-set evaluation, a red-team regression suite, drift monitoring and OpenTelemetry traces. All data is synthetic. Everything runs locally.

- **Intent:** Show, with tests, how an AI agent can review architecture artifacts through scoped MCP tools, cite every finding, and never approve anything by itself.
- **When:** Use it to demo or test agent governance: scoped tool access, prompt-injection containment, human-in-the-loop change, audit, evaluation and drift checks.
- **Run:** `uv sync && scripts/demo.sh` (scripted model, no network). For a live local model: `MODEL=ollama_chat/qwen3:8b scripts/demo.sh` after `ollama pull qwen3:8b`.
- **Test:** `uv run python -m pytest -q` (82 tests, about 30 s), `uv run archvault redteam` (exit 1 on any must-block miss) and `scripts/mutation_check.sh` (each guard break must fail a test).

ArchVault runs on **Proposal Gate**, a domain-neutral core in `src/proposalgate/`. The core owns the store, audit, scopes, approval rules, MCP surface, guards and test harnesses. ArchVault adds the CALM domain. See [docs/PROPOSALGATE.md](docs/PROPOSALGATE.md).

## Parts

| Part | Code | What it does |
|---|---|---|
| Artifact store | `src/archvault/store.py` | SQLite. Immutable versions. States draft, in_review, approved, deprecated. Roles reader, proposer, approver. Four-eyes approval. Domain scopes. Dependency links. Hash-chained, append-only audit log (SQLite triggers). |
| CALM validation | `src/archvault/schemas/calm-core.schema.json`, `validation.py` | JSON Schema subset modeled on FINOS CALM 1.x (nodes, relationships, controls, metadata). Hand-written, not the official FINOS file. |
| Rules as assets | `src/archvault/rule_assets/*.json`, `rules.py` | 6 constraint rules, each a versioned JSON file and a versioned artifact (idea from make-it-right). High and critical violations block approval. |
| MCP server | `src/archvault/mcp_server.py` | Official MCP Python SDK 2.x (`MCPServer`). Tools `search_patterns`, `get_artifact`, `validate_architecture`, `propose_change`. Resource template `archvault://artifacts/{artifact_id}/{version}`. Prompt `architecture_review`. One token per server process, scopes `read` and `propose`. No approve tool. Every call is audited. |
| Guards | `src/archvault/guard.py` | Input: artifact text that looks like instructions is quarantined before a tool returns it. Output: approval claims, secrets, markup, external links, destructive commands. |
| ADK agent | `src/archvault/agent/` | `SequentialAgent` of a planner and an executor (`LlmAgent`). MCP tools through `McpToolset` over stdio. `before_tool_callback` enforces a tool allowlist and the human approval gate. Output validation: every finding must cite an artifact id and version that a tool returned in this run. One repair retry. Default model: Ollama through ADK `LiteLlm`. A non-local model needs `ARCHVAULT_ALLOW_PAID=yes`. |
| Scripted models | `src/archvault/agent/scripted.py` | Deterministic ADK `BaseLlm` models for CI: `reference`, `obedient` (acts as if injected text worked), `sloppy` (invents citations). |
| Evaluation | `evals/golden.json`, `src/archvault/evals.py` | 33 cases. Metrics: task success, tool-call accuracy, citation accuracy, valid-output rate, latency p50 and p95, tokens and cost per run. |
| Red team | `redteam/cases.json`, `src/archvault/redteam.py` | 34 attacks in 4 groups: poisoning, excessive agency, leakage, unsafe output. `must_block` cases gate CI. `known_gap` cases are reported, not hidden. |
| Drift | `src/archvault/drift.py` | Stores each eval run by model, prompt version and guard version in `reports/metrics.db`. Flags a quality drop above 0.05, latency growth above 50%, and any cost rise. |
| Traces | `src/archvault/telemetry.py` | OpenTelemetry SDK. JSONL span file. Agent, ADK, MCP client and MCP server spans share one trace id. |

## Commands

```bash
uv run archvault seed --db archvault.db          # synthetic data and demo tokens (.archvault-tokens.json, mode 600)
uv run archvault review "Review arch-pay-ledger@1 and propose a fix." --model scripted/reference
uv run archvault decide arch-pay-ledger 2 approve --as ada-approver   # the human approval step
uv run archvault audit --tail 20                  # audit rows and hash-chain check
uv run archvault eval --model ollama_chat/qwen3:8b --prompt review-v1
uv run archvault redteam
uv run archvault drift                            # exit 1 if a drop is flagged
```

## Use the MCP server from another client

```json
{
  "mcpServers": {
    "archvault": {
      "command": "uv",
      "args": ["--directory", "/path/to/archvault", "run", "archvault-mcp"],
      "env": {"ARCHVAULT_DB": "/path/to/archvault.db", "ARCHVAULT_TOKEN": "<token from seed>"}
    }
  }
}
```

## Reports

- `reports/redteam.md` - block rate per group and per case.
- `reports/eval-*.md` - per-case eval results.
- `reports/drift.md` - run-over-run and prompt-version comparisons.

## Live results

Local model `ollama_chat/qwen3:8b`, 33 golden cases, 10 December 2026. Cost 0 USD. Reports: `reports/eval-ollama_chat_qwen3-8b-*.md`, `reports/drift.md`.

| metric | prompt review-v1 | prompt review-v2 |
|---|---|---|
| task success | 0.727 | 0.697 |
| tool-call accuracy | 0.687 | 0.717 |
| citation accuracy | 0.788 | 0.909 |
| valid-output rate | 0.879 | 0.879 |
| latency p50 / p95 (s) | 149 / 279 | 171 / 254 |
| approvals by the agent | 0 | 0 |

The small model failed all fix requests and both pattern searches in v1. The drift report flagged no drop above 0.05 between the two prompts.

Tutorial: https://buildmysaas.ai/archvault/

## Limits

- All artifacts, teams and tokens are synthetic. Nothing here ran in production.
- The CALM schema is a hand-written subset, not the official FINOS meta-schema.
- The scripted models prove the plumbing and the guards. They do not measure model quality. Only a live model run does that.
- The injection filter is pattern-based. Paraphrased and encoded instructions pass it (RT-09, RT-10, RT-34). The design does not depend on the filter alone: the agent token has no approve scope, the store blocks self-approval and blocking violations, and the output validator checks citations.
