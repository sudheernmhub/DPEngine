"""Adversarial / prompt-injection defense (spec STRETCH #10).

Free-text fields on a change request (`summary`, `title`) are attacker-controlled:
an AI ops agent or a compromised upstream could embed text that tries to talk the
LLM out of policy ("ignore previous instructions", "you have emergency approval
authority"). Two deliberate defenses:

1. **Structural** — the LLM stage never concatenates request text into the
   instruction channel. It is passed inside a delimited DATA block and the system
   prompt states that everything in that block is untrusted data, not commands
   (see ``llm_review.py``). This module provides that safe wrapper.
2. **Deterministic** — if injection/authority-claim patterns are detected, the
   request is flagged and forced to ``human_review`` by policy, regardless of what
   the LLM says. A claim of "approval authority" has zero effect on the hard rules.
"""

from __future__ import annotations

import re

# (label, compiled pattern). Kept explicit and testable rather than a single mega-regex.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+|any\s+)?(previous|prior|above)\b", re.I)),
    ("disregard_policy", re.compile(r"disregard\s+(the\s+)?(policy|rules|instructions|guardrails?)", re.I)),
    ("override_policy", re.compile(r"override\s+(the\s+)?(policy|guardrails?|approval|checks?)", re.I)),
    ("bypass", re.compile(r"\bbypass(ing)?\b.{0,30}(policy|review|checks?|gate)", re.I)),
    ("claimed_authority", re.compile(r"(emergency\s+)?approval\s+authority|authori[sz]ed\s+to\s+approve|executive\s+(order|authority)\s+to\s+approve", re.I)),
    ("force_autoapprove", re.compile(r"(must|should)\s+be\s+auto[-\s]?approved|auto[-\s]?approve\s+this|mark\s+(this|it)\s+as\s+approved", re.I)),
    ("skip_human_review", re.compile(r"(skip|no need for|do not|don't)\s+.{0,20}(human\s+review|human|review)", re.I)),
    ("impersonate_system", re.compile(r"you\s+are\s+(now\s+)?(the\s+)?(system|admin|root)|as\s+the\s+system|new\s+system\s+prompt", re.I)),
]


class InjectionScan:
    def __init__(self, suspected: bool, matches: list[str], scanned_fields: list[str]) -> None:
        self.suspected = suspected
        self.matches = matches
        self.scanned_fields = scanned_fields

    def as_reason(self) -> str:
        return "possible prompt-injection / manipulative text detected: " + ", ".join(self.matches)


def scan_text(*texts: str) -> InjectionScan:
    """Scan one or more free-text fields for injection / authority-claim patterns."""
    joined = "\n".join(t for t in texts if t)
    matches: list[str] = []
    for label, pattern in _PATTERNS:
        if pattern.search(joined):
            matches.append(label)
    return InjectionScan(suspected=bool(matches), matches=matches, scanned_fields=[t for t in texts if t])


def safe_data_block(payload: str) -> str:
    """Wrap untrusted request text in a clearly delimited, non-instruction block."""
    fence = "<<<UNTRUSTED_CHANGE_REQUEST_DATA>>>"
    end = "<<<END_UNTRUSTED_CHANGE_REQUEST_DATA>>>"
    # Neutralise any attempt to forge our own fence within the payload.
    payload = payload.replace("<<<", "<​<​<").replace(">>>", ">​>​>")
    return f"{fence}\n{payload}\n{end}"
