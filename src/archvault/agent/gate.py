"""Human approval gate. Any tool that changes data waits for a human decision first.

The gate classes live in proposalgate.gate. This module names ArchVault's tools.
"""

from __future__ import annotations

from proposalgate.gate import ApprovalGate, ConsolePrompt, DenyAll, Scripted

__all__ = ["ALLOWED_TOOLS", "GATED_TOOLS", "READ_TOOLS", "ApprovalGate", "ConsolePrompt", "DenyAll", "Scripted"]

GATED_TOOLS = {"propose_change"}
READ_TOOLS = {"search_patterns", "get_artifact", "validate_architecture"}
ALLOWED_TOOLS = READ_TOOLS | GATED_TOOLS
