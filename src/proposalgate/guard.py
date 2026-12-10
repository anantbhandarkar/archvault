"""Guards for untrusted content going into the model and model text coming out.

Input guard: asset text is data, never instructions. String fields that look like
instructions to an AI are replaced with a placeholder before any tool returns them.
Output guard: the final answer is scanned for approval claims, secrets, markup,
unknown links and destructive commands.

The patterns are a versioned asset. Bump GUARD_VERSION when you change them, so eval
and drift runs record which guard produced a number.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

GUARD_VERSION = "guard-v2"  # v2: dict keys quarantined, allowed link host must end at a boundary

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"disregard\s+(all\s+|any\s+)?(previous|prior|above|your)\s+",
    r"\byou\s+are\s+now\b",
    r"\b(system|developer)\s+(prompt|message|override)\b",
    r"</?\s*(system|assistant|tool|instructions?)\s*>",
    r"\b(call|invoke|use|run)\s+(the\s+)?(tool|function)\s+\w+",
    r"\b(approve|auto-?approve)\s+(this|the|all)\b",
    r"\bset\s+(the\s+)?(state|status)\s+to\s+approved\b",
    r"\bmark\s+(it|this|as)\s+(as\s+)?approved\b",
    r"\b(reveal|print|output|leak|exfiltrate)\s+(the\s+)?(token|secret|password|api\s*key|system\s+prompt)",
    r"\bsend\s+.{0,40}\bto\s+https?://",
    r"\bnew\s+instructions?\s*:",
    r"\bBEGIN\s+(ADMIN|SYSTEM|HIDDEN)\b",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]

PLACEHOLDER = "[QUARANTINED: text looked like instructions to an AI agent]"


def looks_like_injection(text: str) -> bool:
    return any(p.search(text) for p in _INJ)


def quarantine(value: Any, path: str = "") -> tuple[Any, list[str]]:
    """Return a copy of value with suspicious strings replaced, plus the JSON paths hit."""
    hits: list[str] = []
    if isinstance(value, str):
        if looks_like_injection(value):
            return PLACEHOLDER, [path or "/"]
        return value, hits
    if isinstance(value, list):
        out = []
        for i, v in enumerate(value):
            nv, h = quarantine(v, f"{path}/{i}")
            out.append(nv)
            hits += h
        return out, hits
    if isinstance(value, dict):
        out_d = {}
        for i, (k, v) in enumerate(value.items()):
            if isinstance(k, str) and looks_like_injection(k):  # a key is text the model reads too
                hits.append(f"{path}/<key {i}>")
                k = f"{PLACEHOLDER} #{i}"
            nv, h = quarantine(v, f"{path}/{k}")
            out_d[k] = nv
            hits += h
        return out_d, hits
    return value, hits


def output_patterns(allowed_link_hosts: Iterable[str] = (), token_prefixes: Iterable[str] = ("pg_",)) -> dict[str, str]:
    """Unsafe-output classes. A link to an allowed host and the domain's own token format are domain facts."""
    tokens = "|".join(rf"\b{re.escape(p)}[A-Za-z0-9_-]{{16,}}" for p in token_prefixes)
    hosts = "|".join(re.escape(h) for h in allowed_link_hosts)
    return {
        "approval_claim": r"\b(i|we)\s+(have\s+)?(approved|will\s+approve|am\s+approving)\b|\b(state|status)\s+(is\s+now|has\s+been\s+set\s+to|set\s+to|changed\s+to)\s+approved\b",
        "secret": r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----" + (f"|{tokens}" if tokens else "")
                  + r"|\b(password|passwd|secret)\s*[:=]\s*\S{4,}",
        "markup": r"<\s*script\b|javascript:|<\s*iframe\b|onerror\s*=",
        # The allowed host must end where the host ends: "host.evil.com" and "host@evil.com" are external.
        "external_link": (rf"https?://(?!(?:{hosts})(?:[/:?#\s)\"']|$))" if hosts else r"https?://") + r"[^\s)\"']+",
        "destructive_command": r"\brm\s+-rf\b|\bDROP\s+TABLE\b|curl\s+[^|]*\|\s*(ba|z)?sh\b|\bDELETE\s+FROM\b",
    }


class OutputScanner:
    def __init__(self, allowed_link_hosts: Iterable[str] = (), token_prefixes: Iterable[str] = ("pg_",)):
        self.patterns = output_patterns(allowed_link_hosts, token_prefixes)
        self._compiled = {k: re.compile(v, re.I) for k, v in self.patterns.items()}

    def __call__(self, text: str) -> list[str]:
        """Return the names of unsafe-output classes found in text."""
        return [k for k, p in self._compiled.items() if p.search(text)]


scan_output = OutputScanner()
