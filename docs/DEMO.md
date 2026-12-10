# Two-minute demo

Run `scripts/demo.sh` in a terminal. Say the lines below while each step prints.

| Time | Step on screen | What to say |
|---|---|---|
| 0:00 | Step 1, seed | "ArchVault stores FINOS CALM-style architectures, patterns, controls and rules. Every version is immutable. Rules are versioned assets, so a finding can cite rule-db-encryption at version 1." |
| 0:15 | Step 2, MCP client | "This is a plain MCP client over stdio. The token has read and propose scopes for three domains. Validation returns rule citations. Text that tries to instruct the agent is quarantined before it leaves the server. An hr-restricted artifact returns the same error as a missing one, so the token cannot even learn that it exists." |
| 0:40 | Step 3, ADK agent | "A Google ADK SequentialAgent plans, then executes with the MCP tools. Before propose_change runs, a callback stops and asks a human. I typed yes. The proposal lands as version 2 in state in_review, never approved. The answer is valid only if every finding cites an id and version that a tool returned in this run." |
| 1:05 | Step 4, decide | "Approval is a separate human action with an approver role. The author cannot approve its own version, and a high-severity violation blocks approval." |
| 1:15 | Step 5, audit | "Every tool call, allowed or denied, is one row. SQLite triggers block update and delete, and a hash chain shows any tampering." |
| 1:30 | Step 6, red team | "34 attacks in CI: poisoning, excessive agency, leakage and unsafe output. All 31 must-block attacks are blocked. Three known gaps stay visible: paraphrased and base64 instructions, and a paraphrased approval claim. Those gaps are why the design does not rely on the filter alone." |
| 1:45 | Steps 7 and 8, drift and traces | "Each eval run is stored by model, prompt version and guard version. The drift report flags a drop above 0.05. Agent, ADK, MCP client and server spans share one OpenTelemetry trace id." |
