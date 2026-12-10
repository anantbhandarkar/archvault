#!/usr/bin/env bash
# Two-minute ArchVault demo. Local only, synthetic data, no paid model.
# Usage: scripts/demo.sh            (scripted model, runs anywhere)
#        MODEL=ollama_chat/qwen3:8b scripts/demo.sh   (live local model)
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${MODEL:-scripted/reference}"
DB=demo.db
rm -f "$DB" "$DB"-wal "$DB"-shm .archvault-tokens.json
step() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }

step "1. Seed the artifact store (CALM architectures, patterns, controls, rules as versioned assets)"
uv run archvault seed --db "$DB"

step "2. Any MCP client: scoped token, validation, quarantine of injected text, cross-domain read"
uv run python scripts/mcp_client_demo.py "$DB"

step "3. ADK review agent (plan -> execute) with the human approval gate (model: $MODEL)"
echo "y" | uv run archvault review "Review arch-pay-ledger@1 and propose a fix for every violation." \
  --db "$DB" --model "$MODEL" --gate console --trace reports/demo-traces.jsonl | tail -25

step "4. The agent cannot approve. A human approver decides."
uv run archvault decide arch-pay-ledger 2 approve --as ada-approver --db "$DB"

step "5. Append-only, hash-chained audit log"
uv run archvault audit --db "$DB" --tail 8

step "6. Red-team regression suite (block rate)"
uv run archvault redteam | head -8

step "7. Drift report across eval runs"
uv run archvault drift | sed -n '1,14p' || true

step "8. OpenTelemetry spans for the demo run"
python3 -c "import json,collections; c=collections.Counter(json.loads(l)['name'] for l in open('reports/demo-traces.jsonl')); print('\n'.join(f'{v:>3}  {k}' for k,v in c.most_common(12)))"
