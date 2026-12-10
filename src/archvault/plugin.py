"""ArchVault as a Proposal Gate domain plugin, for the `proposalgate` command line.

    uv run proposalgate redteam --plugin archvault.plugin
    uv run proposalgate eval --plugin archvault.plugin --model scripted/reference
    uv run proposalgate export-promptfoo --plugin archvault.plugin --out promptfooconfig.json
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ArchVaultPlugin:
    name: str = "archvault"
    golden_path: str = "evals/golden.json"
    redteam_path: str = "redteam/cases.json"
    promptfoo_provider: str = "file://src/archvault/promptfoo_provider.py"

    async def run_eval(self, model: str, prompt_version: str = "review-v1", limit: int | None = None,
                       note: str = "", trace_file: str | None = None) -> dict:
        from .evals import run_eval
        return await run_eval(model, prompt_version, golden=self.golden_path, limit=limit, note=note, trace_file=trace_file)

    async def run_redteam(self, cases_path: str | None = None) -> dict:
        from .redteam import run_suite
        return await run_suite(cases_path or self.redteam_path)


PLUGIN = ArchVaultPlugin()
