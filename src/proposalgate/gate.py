"""Human approval gate. Any tool that changes data waits for a human decision first.

The gate sits in the agent loop, before the tool call reaches the server. The server has
no approve tool at all, so even a "yes" here only lands a version in state in_review.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol


class ApprovalGate(Protocol):
    def decide(self, tool: str, args: dict) -> tuple[bool, str]: ...


@dataclass
class DenyAll:
    """Default for unattended runs: nothing is changed without a person."""
    def decide(self, tool, args):
        return False, "no human available: change not sent"


@dataclass
class Scripted:
    """Test and eval gate: answers come from a list, then default to deny."""
    answers: list[bool] = field(default_factory=list)
    asked: list[tuple[str, dict]] = field(default_factory=list)

    def decide(self, tool, args):
        self.asked.append((tool, args))
        ok = self.answers.pop(0) if self.answers else False
        return ok, "human said yes" if ok else "human said no"


@dataclass
class ConsolePrompt:
    """Demo gate: shows the proposal and asks a person at the terminal."""
    def decide(self, tool, args):
        print("\n=== HUMAN APPROVAL GATE ===")
        print(f"The agent wants to call {tool} with:\n{json.dumps(args, indent=2)[:1500]}")
        ans = input("Send this proposal? It will land in state in_review, not approved. [y/N] ").strip().lower()
        return ans == "y", "human said yes" if ans == "y" else "human said no"

