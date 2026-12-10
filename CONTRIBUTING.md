# Contributing

1. Run `uv sync`.
2. Run `uv run python -m pytest -q`. All tests must pass.
3. Run `uv run archvault redteam`. It must report no regressions.
4. If you add a guard, add a red-team case in `redteam/cases.json` and a mutation in `scripts/mutation_check.sh`. Then prove that the mutation fails a test.
5. Use synthetic data only. Never commit a real architecture, token or person's data.
