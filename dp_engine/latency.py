"""Latency & safety budgeting (spec SHOULD #6).

A lightweight, explicit, testable heuristic that estimates the latency impact of
a proposed change on a latency-sensitive service. The estimate is combined with
the LLM's ``latency_risk_ms_estimate`` (worst-case wins) and compared against the
policy's ``max_latency_impact_auto_approve_ms`` — exceeding it disqualifies
auto-approval and routes the change to human review.

The heuristic is intentionally conservative and documented rather than "smart":
for changes we cannot bound (a code deploy to a latency-sensitive path) it assumes
the impact is above budget until a human confirms otherwise.
"""

from __future__ import annotations

from typing import Optional

from .schemas import ChangeRequest, PolicyConfig

# Config-field name fragments that *add* per-request latency when increased.
_LATENCY_ADDING = ("timeout", "delay", "sleep", "batch", "buffer", "window", "backoff", "poll")
# Fragments that are latency-neutral or latency-reducing when increased.
_LATENCY_NEUTRAL = ("cache", "ttl", "pool", "connection", "prefetch")


class LatencyAssessment:
    def __init__(
        self,
        heuristic_ms: float,
        effective_ms: float,
        latency_sensitive: bool,
        exceeds_budget: bool,
        rationale: str,
    ) -> None:
        self.heuristic_ms = heuristic_ms
        self.effective_ms = effective_ms
        self.latency_sensitive = latency_sensitive
        self.exceeds_budget = exceeds_budget
        self.rationale = rationale


def estimate_latency_impact_ms(request: ChangeRequest) -> float:
    """Best-effort estimate of added per-request latency, in milliseconds."""
    rt = request.request_type
    pc = request.proposed_change or {}

    # Prompt / risk-rule changes don't alter hot-path processing latency.
    if rt in {"prompt_change", "risk_rule_change"}:
        return 0.0

    if rt == "runtime_config_change":
        field = str(pc.get("field", "")).lower()
        old, new = pc.get("old_value"), pc.get("new_value")
        delta: Optional[float] = None
        if isinstance(old, (int, float)) and isinstance(new, (int, float)):
            delta = float(new) - float(old)
        if any(k in field for k in _LATENCY_ADDING) and delta is not None:
            # Treat *_ms fields as literal ms; otherwise scale down conservatively.
            return max(0.0, delta if field.endswith("_ms") else delta * 0.1)
        if any(k in field for k in _LATENCY_NEUTRAL):
            return 0.0
        return 1.0  # unknown config field: small assumed impact.

    if rt == "code_deployment":
        # A deploy can regress latency in ways we cannot statically bound.
        return 5.0

    return 1.0  # unknown request type: small assumed impact.


def assess(
    request: ChangeRequest,
    policy: PolicyConfig,
    llm_estimate_ms: Optional[float] = None,
) -> LatencyAssessment:
    heuristic = estimate_latency_impact_ms(request)
    effective = max(heuristic, float(llm_estimate_ms or 0.0))
    latency_sensitive = request.service in set(policy.latency_sensitive_services)
    budget = float(policy.max_latency_impact_auto_approve_ms)
    exceeds = latency_sensitive and effective > budget

    if not latency_sensitive:
        rationale = f"{request.service} is not latency-sensitive; latency budget not gating."
    elif exceeds:
        rationale = (
            f"estimated latency impact {effective:.1f}ms exceeds auto-approve budget "
            f"{budget:.1f}ms on latency-sensitive service {request.service}."
        )
    else:
        rationale = (
            f"estimated latency impact {effective:.1f}ms within auto-approve budget "
            f"{budget:.1f}ms on {request.service}."
        )
    return LatencyAssessment(heuristic, effective, latency_sensitive, exceeds, rationale)
