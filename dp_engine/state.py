"""The gateway state machine and its transition guard.

The required flow is:

    INGESTED -> POLICY_CHECKED -> LLM_REVIEWED -> DECISION_RECONCILED
             -> HUMAN_REVIEW_REQUIRED (if applicable) -> FINALISED

The guard makes it *structurally* impossible to reach a reconciled/executable
state without both the deterministic policy check and the LLM review having
completed first. Every advance is timestamped into an ordered stage history that
is preserved verbatim in ``final_decisions.json`` (spec §5).
"""

from __future__ import annotations

from datetime import datetime, timezone

from .schemas import StageRecord

# Canonical stage names.
INGESTED = "INGESTED"
POLICY_CHECKED = "POLICY_CHECKED"
LLM_REVIEWED = "LLM_REVIEWED"
DECISION_RECONCILED = "DECISION_RECONCILED"
HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"
FINALISED = "FINALISED"

# Each stage may only be entered once all of its prerequisites are present.
PREREQUISITES: dict[str, set[str]] = {
    INGESTED: set(),
    POLICY_CHECKED: {INGESTED},
    LLM_REVIEWED: {POLICY_CHECKED},
    DECISION_RECONCILED: {POLICY_CHECKED, LLM_REVIEWED},
    HUMAN_REVIEW_REQUIRED: {DECISION_RECONCILED},
    FINALISED: {DECISION_RECONCILED},
}

# The two mandatory gates that must complete before a request may become
# auto_approve / executable.
MANDATORY_GATES = {POLICY_CHECKED, LLM_REVIEWED}


class StateTransitionError(RuntimeError):
    """Raised when a stage is entered before its prerequisites are met."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StageTracker:
    """Ordered, guarded stage history for a single change request."""

    def __init__(self) -> None:
        self._records: list[StageRecord] = []

    @property
    def records(self) -> list[StageRecord]:
        return list(self._records)

    @property
    def completed(self) -> set[str]:
        return {r.stage for r in self._records}

    def has(self, stage: str) -> bool:
        return stage in self.completed

    def advance(self, stage: str, detail: str = "") -> StageRecord:
        if stage not in PREREQUISITES:
            raise StateTransitionError(f"unknown stage: {stage}")
        missing = PREREQUISITES[stage] - self.completed
        if missing:
            raise StateTransitionError(
                f"cannot enter {stage}: missing prerequisite stages {sorted(missing)}"
            )
        record = StageRecord(stage=stage, timestamp=_now(), detail=detail)
        self._records.append(record)
        return record

    def gates_passed(self) -> bool:
        """True only when both mandatory gates have completed."""
        return MANDATORY_GATES.issubset(self.completed)

    def assert_executable_allowed(self) -> None:
        """Guard the hard invariant: no request may be marked auto_approve /
        executable before both deterministic policy and LLM review complete."""
        if not self.gates_passed():
            missing = MANDATORY_GATES - self.completed
            raise StateTransitionError(
                "refusing to mark executable: mandatory gates not completed "
                f"({sorted(missing)})"
            )
