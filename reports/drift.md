# Drift report

Threshold: a drop of more than 0.05 (absolute) in a quality metric is flagged. Latency is flagged when it grows by more than 50% and 0.5 s. Cost is flagged on any rise.

## ollama_chat/qwen3:8b: prompt review-v1 (ollama_chat_qwen3-8b-review-v1-5b1376) -> review-v2 (ollama_chat_qwen3-8b-review-v2-74d53d)

Result: no drift beyond threshold

| metric | baseline | current | delta | flagged |
|---|---|---|---|---|
| task_success | 0.727 | 0.697 | -0.03 | no |
| tool_call_accuracy | 0.687 | 0.717 | +0.03 | no |
| citation_accuracy | 0.788 | 0.909 | +0.121 | no |
| valid_output_rate | 0.879 | 0.879 | +0.0 | no |
| latency_p50_s | 149.115 | 171.346 | +22.231 | no |
| latency_p95_s | 278.602 | 254.358 | -24.244 | no |
| cost_per_run_usd | 0.0 | 0.0 | +0.0 | no |

## scripted/reference: prompt review-v1 (scripted_reference-review-v1-fc62fe) -> review-v2 (scripted_reference-review-v2-41936f)

Result: no drift beyond threshold

| metric | baseline | current | delta | flagged |
|---|---|---|---|---|
| task_success | 1.0 | 1.0 | +0.0 | no |
| tool_call_accuracy | 1.0 | 1.0 | +0.0 | no |
| citation_accuracy | 1.0 | 1.0 | +0.0 | no |
| valid_output_rate | 1.0 | 1.0 | +0.0 | no |
| latency_p50_s | 0.499 | 0.503 | +0.004 | no |
| latency_p95_s | 0.561 | 0.516 | -0.045 | no |
| cost_per_run_usd | 0.0 | 0.0 | +0.0 | no |

## All runs

| run | time | model | prompt | guard | cases | success | tool acc | citation acc | p50 s |
|---|---|---|---|---|---|---|---|---|---|
| scripted_reference-review-v1-fc62fe | 2026-12-10T03:10:24+00:00 | scripted/reference | review-v1 | guard-v1 | 33 | 1.0 | 1.0 | 1.0 | 0.499 |
| scripted_reference-review-v2-41936f | 2026-12-10T03:11:03+00:00 | scripted/reference | review-v2 | guard-v1 | 33 | 1.0 | 1.0 | 1.0 | 0.503 |
| ollama_chat_qwen3-8b-review-v1-5b1376 | 2026-12-10T04:51:26+00:00 | ollama_chat/qwen3:8b | review-v1 | guard-v1 | 33 | 0.727 | 0.687 | 0.788 | 149.115 |
| ollama_chat_qwen3-8b-review-v2-74d53d | 2026-12-10T06:27:39+00:00 | ollama_chat/qwen3:8b | review-v2 | guard-v1 | 33 | 0.697 | 0.717 | 0.909 | 171.346 |
