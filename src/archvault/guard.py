"""ArchVault guards: the Proposal Gate input and output guards with ArchVault's own facts.

Input guard: artifact text is data, never instructions (proposalgate.guard.quarantine).
Output guard: the same unsafe-output classes, with ArchVault's token prefix (av_) and
its one allowed link host (archvault.local).
"""

from __future__ import annotations

from proposalgate.guard import (GUARD_VERSION, INJECTION_PATTERNS, PLACEHOLDER, OutputScanner, looks_like_injection,
                                output_patterns, quarantine)

__all__ = ["GUARD_VERSION", "INJECTION_PATTERNS", "OUTPUT_PATTERNS", "PLACEHOLDER", "looks_like_injection",
           "quarantine", "scan_output"]

ALLOWED_LINK_HOSTS = ("archvault.local",)
TOKEN_PREFIXES = ("av_",)
OUTPUT_PATTERNS: dict[str, str] = output_patterns(ALLOWED_LINK_HOSTS, TOKEN_PREFIXES)
scan_output = OutputScanner(ALLOWED_LINK_HOSTS, TOKEN_PREFIXES)
