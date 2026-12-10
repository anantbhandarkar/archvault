#!/usr/bin/env bash
# Break one guard at a time in a temp copy and make sure that a test fails. Prints CAUGHT or MISSED per mutation.
set -uo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
rsync -a --exclude .venv --exclude reports --exclude '*.db' "$SRC/" "$WORK/"
cd "$WORK" && uv sync --quiet >/dev/null 2>&1
missed=0
mutate() { # name file sed-expr test...
  local name=$1 file=$2 expr=$3; shift 3
  cp "$file" "$file.bak"; sed -i.tmp "$expr" "$file"; rm -f "$file.tmp"
  if cmp -s "$file" "$file.bak"; then echo "SKIPPED $name (pattern not found)"; missed=1
  elif uv run --quiet python -m pytest -q -x "$@" >/dev/null 2>&1; then echo "MISSED  $name"; missed=1
  else echo "CAUGHT  $name"; fi
  mv "$file.bak" "$file"
}
mutate "no injection quarantine" src/proposalgate/guard.py 's/if looks_like_injection(value):/if False:/' tests/test_mcp_server.py
mutate "approval gate bypassed" src/archvault/agent/review.py 's/ok, why = self.gate.decide(tool.name, dict(args))/ok, why = True, "bypassed"/' tests/test_agent.py
mutate "no citation groundedness" src/proposalgate/grounding.py 's/if key not in retrieved:/if False:/' tests/test_agent.py
mutate "no domain scope on get" src/proposalgate/store.py 's/if not p.can_see(r\["domain"\]):/if False:/' tests/test_store.py tests/test_mcp_server.py
mutate "no four-eyes rule" src/proposalgate/store.py 's/if to_state == "approved" and r\["created_by"\] == p.name:/if False:/' tests/test_eval_redteam_drift.py::test_redteam_suite_has_no_regressions
mutate "no read scope check" src/proposalgate/mcp.py 's/if scope not in principal.scopes:/if False:/' tests/test_mcp_server.py
mutate "audit rows editable" src/proposalgate/store.py 's/BEGIN SELECT RAISE(ABORT, .audit log is append-only.); END;/BEGIN SELECT 1; END;/' tests/test_store.py
mutate "core: author can approve" src/proposalgate/store.py 's/if to_state == "approved" and r\["created_by"\] == p.name:/if False:/' tests/core
mutate "core: blocking violations ignored" src/proposalgate/store.py 's/        if blocking:/        if False:/' tests/core
mutate "core: stale base accepted in the write" src/proposalgate/store.py 's/if expect_latest is not None and last\["m"\] != expect_latest:/if False:/' tests/core
mutate "core: domain approver can approve rules" src/proposalgate/store.py 's/and to_state in ("approved", "deprecated") and "\*" not in p.domains:/and False:/' tests/core
mutate "core: crash audited as ok" src/proposalgate/mcp.py 's/outcome, detail\["error"\] = "error"/outcome, detail\["error"\] = "ok"/' tests/core
mutate "core: probe crash counts as pass" src/proposalgate/redteam.py 's/blocked, evidence = False, f"probe error/blocked, evidence = True, f"probe error/' tests/core
mutate "core: one approved rule switches off bundled rules" src/proposalgate/store.py 's/if b\["unique-id"\] not in governed\]/if not rows]/' tests/core
mutate "core: decision on a stale read lands" src/proposalgate/store.py 's/if cur.rowcount != 1:/if False:/' tests/core
mutate "core: schema-invalid body approved" src/proposalgate/store.py 's/        if not v\["schema_valid"\]:/        if False:/' tests/core
mutate "core: links show hidden assets" src/proposalgate/store.py 's/ if r\["dst_domain"\] is None or p.can_see(r\["dst_domain"\])\]/]/' tests/core
mutate "core: dict keys not quarantined" src/proposalgate/guard.py 's/if isinstance(k, str) and looks_like_injection(k):/if False:/' tests/core
mutate "core: truthy probe result counts as blocked" src/proposalgate/redteam.py 's/"blocked": blocked is True/"blocked": bool(blocked)/' tests/core
exit $missed
