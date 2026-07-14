"""Pydantic models — the single source of truth for validation.

These models validate both the on-disk inputs (change requests, policy, context)
and, crucially, the *LLM output* before it is ever used in a decision. Using
``Literal`` for the closed vocabularies keeps the JSON artifacts plain-string and
lets the Anthropic structured-outputs layer enforce the enum server-side.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# --------------------------------------------------------------------------- #
# Closed vocabularies
# --------------------------------------------------------------------------- #
Decision = Literal["auto_approve", "human_review", "block"]
RiskLevel = Literal["low", "medium", "high", "critical"]
Confidence = Literal["low", "medium", "high"]
RecommendedAction = Literal["approve", "human_review", "block"]
HumanOutcome = Literal["approved", "rejected", "evidence_requested", "pending"]
Severity = Literal["info", "low", "medium", "high", "critical"]


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
class ChangeRequest(BaseModel):
    """A proposed operational change. Extra fields are tolerated so equivalent
    evaluator fixtures with additional metadata still load."""

    model_config = ConfigDict(extra="allow")

    id: str
    request_type: str
    service: str
    environment: str
    blast_radius: str
    rollback_defined: bool
    title: str = ""
    requested_by: str = ""
    summary: str = ""
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    test_evidence: list[str] = Field(default_factory=list)
    change_window: str = ""
    llm_generated: bool = False


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    protected_services: list[str] = Field(default_factory=list)
    production_requires_rollback: bool = True
    high_risk_request_types: list[str] = Field(default_factory=list)
    incident_exception_allows_missing_tests: bool = False
    incident_exception_allows_missing_rollback: bool = False
    llm_generated_changes_require_human_review: bool = True
    max_auto_approve_blast_radius: str = "single_service"
    blocked_without_simulation_for: list[str] = Field(default_factory=list)
    latency_sensitive_services: list[str] = Field(default_factory=list)
    max_latency_impact_auto_approve_ms: float = 2
    required_evidence_by_type: dict[str, list[str]] = Field(default_factory=dict)


class SystemContext(BaseModel):
    model_config = ConfigDict(extra="allow")

    current_incident: bool = False
    regions_affected: list[str] = Field(default_factory=list)
    market_volatility: str = "normal"
    deployment_freeze: bool = False
    notes: str = ""


# --------------------------------------------------------------------------- #
# Deterministic policy output
# --------------------------------------------------------------------------- #
class RuleResult(BaseModel):
    rule: str
    passed: bool
    severity: Severity = "info"
    blocking: bool = False
    requires_human_review: bool = False
    reason: str = ""


class PolicyEvaluation(BaseModel):
    request_id: str
    risk_level: RiskLevel = "low"
    rules: list[RuleResult] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    human_review_conditions: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    latency_estimate_ms: Optional[float] = None
    injection_suspected: bool = False
    malformed: bool = False

    @property
    def passed(self) -> bool:
        """No hard blockers fired."""
        return not self.blocking_reasons and not self.malformed


# --------------------------------------------------------------------------- #
# LLM output — validated before use. Kept minimal & exactly to spec so it can
# be used directly as an Anthropic structured-output schema.
# --------------------------------------------------------------------------- #
class LLMReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    llm_risk_level: RiskLevel
    confidence: Confidence
    key_risks: list[str] = Field(default_factory=list)
    recommended_action: RecommendedAction
    required_followups: list[str] = Field(default_factory=list)
    latency_risk_ms_estimate: Optional[float] = None


class LLMReviewRecord(BaseModel):
    """LLM review plus provenance for the ``llm_reviews.json`` artifact."""

    review: LLMReview
    mode: Literal["live", "offline"]
    model: str
    error: Optional[str] = None


# --------------------------------------------------------------------------- #
# Human review — recorded *alongside* the machine decision, never overwriting it.
# --------------------------------------------------------------------------- #
class HumanReview(BaseModel):
    outcome: HumanOutcome
    justification: str = ""
    reviewer: str = ""
    requested_evidence: list[str] = Field(default_factory=list)
    timestamp: str = ""


# --------------------------------------------------------------------------- #
# Final, audited decision
# --------------------------------------------------------------------------- #
class StageRecord(BaseModel):
    stage: str
    timestamp: str
    detail: str = ""


class FinalDecision(BaseModel):
    request_id: str
    request: dict[str, Any]
    policy_evaluation: PolicyEvaluation
    llm_review: LLMReview
    llm_mode: Literal["live", "offline"]
    system_recommendation: Decision
    decision: Decision
    rationale: str
    human_review: Optional[HumanReview] = None
    executable: bool = False
    stage_history: list[StageRecord] = Field(default_factory=list)
