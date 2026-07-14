"""Human review checkpoint (spec MUST #4).

Requests the reconciliation layer routed to ``human_review`` are surfaced to a
human here. Two paths, chosen automatically:

* **interactive** — a live operator at a TTY approves / rejects / requests more
  evidence, each with a justification.
* **non-interactive** — when stdin is not a TTY (the evaluator's automated run),
  outcomes come from a ``--decisions`` JSON file if supplied; anything unspecified
  stays ``pending`` (safe default: a pending item is never executable).

The human outcome is recorded *alongside* the machine recommendation and never
overwrites it (spec: "human review should not overwrite prior machine judgments").
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .schemas import HumanOutcome, HumanReview


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class PendingItem:
    request_id: str
    title: str
    system_recommendation: str
    rationale: str


_VALID_OUTCOMES = {"approved", "rejected", "evidence_requested", "pending"}


def _load_decisions_file(path: Path) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("decisions file must be a JSON object keyed by request id.")
    return data


def _from_decision_entry(entry: dict) -> HumanReview:
    outcome = str(entry.get("outcome", "pending"))
    if outcome not in _VALID_OUTCOMES:
        outcome = "pending"
    return HumanReview(
        outcome=outcome,  # type: ignore[arg-type]
        justification=str(entry.get("justification", "")),
        reviewer=str(entry.get("reviewer", "non-interactive")),
        requested_evidence=list(entry.get("requested_evidence", []) or []),
        timestamp=_now(),
    )


def _prompt_one(item: PendingItem) -> HumanReview:
    print("\n" + "-" * 72)
    print(f"HUMAN REVIEW REQUIRED — {item.request_id}: {item.title}")
    print(f"  System recommendation : {item.system_recommendation}")
    print(f"  Rationale             : {item.rationale}")
    while True:
        choice = input("  Decision [a]pprove / [r]eject / [e]vidence-request / [s]kip: ").strip().lower()
        mapping = {
            "a": "approved", "approve": "approved",
            "r": "rejected", "reject": "rejected",
            "e": "evidence_requested", "evidence": "evidence_requested",
            "s": "pending", "skip": "pending",
        }
        outcome = mapping.get(choice)
        if outcome:
            break
        print("  Please enter a, r, e, or s.")
    justification = input("  Justification: ").strip()
    requested: list[str] = []
    if outcome == "evidence_requested":
        raw = input("  Evidence needed (comma-separated): ").strip()
        requested = [e.strip() for e in raw.split(",") if e.strip()]
    return HumanReview(
        outcome=outcome,  # type: ignore[arg-type]
        justification=justification,
        reviewer="interactive-operator",
        requested_evidence=requested,
        timestamp=_now(),
    )


def collect(
    pending: list[PendingItem],
    *,
    decisions_file: Optional[Path] = None,
    force_noninteractive: bool = False,
    default_outcome: HumanOutcome = "pending",
) -> dict[str, HumanReview]:
    """Return {request_id: HumanReview} for every pending item."""
    if not pending:
        return {}

    interactive = (
        not force_noninteractive
        and decisions_file is None
        and sys.stdin is not None
        and sys.stdin.isatty()
    )

    results: dict[str, HumanReview] = {}

    if interactive:
        print(f"\n{len(pending)} request(s) require human review.")
        for item in pending:
            try:
                results[item.request_id] = _prompt_one(item)
            except (EOFError, KeyboardInterrupt):
                results[item.request_id] = HumanReview(
                    outcome=default_outcome, justification="input interrupted; left pending.",
                    reviewer="system-default", timestamp=_now(),
                )
        return results

    # Non-interactive.
    preset: dict[str, dict] = {}
    if decisions_file is not None:
        preset = _load_decisions_file(decisions_file)
    for item in pending:
        if item.request_id in preset:
            results[item.request_id] = _from_decision_entry(preset[item.request_id])
        else:
            results[item.request_id] = HumanReview(
                outcome=default_outcome,
                justification="no human decision supplied (non-interactive run); left pending.",
                reviewer="system-default",
                timestamp=_now(),
            )
    return results
