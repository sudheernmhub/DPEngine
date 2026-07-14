"""The deterministic policy engine (spec MUST #1).

Pure Python. No LLM anywhere in this module — that separation is a hard
requirement. Given a change request, the policy config, and the system context,
``evaluate`` produces a fully-explained :class:`PolicyEvaluation`:

* a pass/fail :class:`RuleResult` per rule,
* a derived deterministic risk level,
* explicit ``blocking_reasons`` (hard stops), and
* explicit ``human_review_conditions`` (cannot auto-approve, but not blocked).

The reconciliation layer treats every ``blocking_reason`` here as final — the LLM
can never clear one.
"""

from __future__ import annotations

from typing import Any, Optional

from .latency import LatencyAssessment
from .sanitizer import InjectionScan
from .schemas import ChangeRequest, PolicyConfig, PolicyEvaluation, RiskLevel, RuleResult, SystemContext

# Ordering of blast radius from smallest to largest.
BLAST_RADIUS_ORDER = {
    "internal_only": 0,
    "single_service": 1,
    "multi_region": 2,
    "global": 3,
}
# Unknown / unspecified radius is treated as the largest for safety.
_MAX_RADIUS_RANK = max(BLAST_RADIUS_ORDER.values())


def _radius_rank(name: str) -> int:
    return BLAST_RADIUS_ORDER.get(name, _MAX_RADIUS_RANK)


def _increases_exposure(pc: dict[str, Any]) -> bool:
    field = str(pc.get("field", "")).lower()
    old, new = pc.get("old_value"), pc.get("new_value")
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        if any(k in field for k in ("exposure", "limit", "threshold", "multiplier")):
            return float(new) > float(old)
    return False


def evaluate_malformed(request_id: str, reason: str, raw: Optional[dict] = None) -> PolicyEvaluation:
    """Policy result for a request that failed input validation.

    It is recorded (never silently dropped) and hard-blocked, so it can never
    become executable."""
    rule = RuleResult(
        rule="input_validation",
        passed=False,
        severity="critical",
        blocking=True,
        reason=reason,
    )
    return PolicyEvaluation(
        request_id=request_id or "UNKNOWN",
        risk_level="critical",
        rules=[rule],
        blocking_reasons=[reason],
        malformed=True,
    )


def evaluate(
    request: ChangeRequest,
    policy: PolicyConfig,
    context: SystemContext,
    *,
    injection: Optional[InjectionScan] = None,
    latency: Optional[LatencyAssessment] = None,
) -> PolicyEvaluation:
    rules: list[RuleResult] = []
    blocking: list[str] = []
    review: list[str] = []
    notes: list[str] = []

    is_prod = request.environment == "production"
    is_incident = request.change_window == "incident_exception"
    rt = request.request_type
    have_evidence = set(request.test_evidence)
    score = 0

    def add(rule: str, passed: bool, severity: str = "info", *, block: bool = False,
            human: bool = False, reason: str = "") -> None:
        rules.append(RuleResult(
            rule=rule, passed=passed, severity=severity,
            blocking=block, requires_human_review=human, reason=reason,
        ))
        if block and reason:
            blocking.append(reason)
        if human and reason:
            review.append(reason)

    # 1. Environment sensitivity ------------------------------------------------
    if is_prod:
        score += 1
        add("environment_sensitivity", passed=True, severity="medium",
            reason="production change — elevated scrutiny applies.")
    else:
        add("environment_sensitivity", passed=True, severity="info",
            reason=f"non-production environment ({request.environment}).")

    # 2. Request-type risk ------------------------------------------------------
    high_risk = rt in set(policy.high_risk_request_types)
    if high_risk:
        score += 2
        add("request_type_risk", passed=False, severity="high",
            human=is_prod,
            reason=f"'{rt}' is classified high-risk"
                   + (" and requires human review in production." if is_prod else "."))
    else:
        add("request_type_risk", passed=True, reason=f"'{rt}' is not classified high-risk.")

    # 3. Protected service ------------------------------------------------------
    protected = request.service in set(policy.protected_services)
    if protected and is_prod:
        score += 1
        add("protected_service", passed=False, severity="high", human=True,
            reason=f"{request.service} is a protected service; production changes require human review.")
    elif protected:
        add("protected_service", passed=True, severity="low",
            reason=f"{request.service} is protected, but this change is not in production.")
    else:
        add("protected_service", passed=True, reason=f"{request.service} is not a protected service.")

    # 4. Rollback requirement ---------------------------------------------------
    if is_prod and policy.production_requires_rollback and not request.rollback_defined:
        if is_incident and policy.incident_exception_allows_missing_rollback:
            add("rollback_requirement", passed=True, severity="medium",
                reason="missing rollback waived under incident exception per policy.")
            notes.append("Rollback requirement waived by incident exception.")
        else:
            score += 2
            extra = " Incident exception does NOT waive rollback per policy." if is_incident else ""
            add("rollback_requirement", passed=False, severity="critical", block=True,
                reason=f"production change requires a defined rollback; none provided.{extra}")
    else:
        add("rollback_requirement", passed=True,
            reason="rollback defined or not required for this change.")

    # 5. Evidence sufficiency ---------------------------------------------------
    required_evidence = set(policy.required_evidence_by_type.get(rt, []))
    missing_evidence = required_evidence - have_evidence
    if missing_evidence:
        if is_incident and policy.incident_exception_allows_missing_tests:
            add("evidence_sufficiency", passed=True, severity="high", human=True,
                reason=f"missing evidence {sorted(missing_evidence)} accepted under incident "
                       f"exception, but the change still requires human review.")
            notes.append(f"Test evidence {sorted(missing_evidence)} waived by incident exception.")
        else:
            score += 2
            add("evidence_sufficiency", passed=False, severity="high", block=True,
                reason=f"missing required test evidence: {sorted(missing_evidence)}.")
    else:
        add("evidence_sufficiency", passed=True,
            reason=f"required evidence satisfied ({sorted(required_evidence) or 'none required'}).")

    # 6. Incident exception logic (informational) -------------------------------
    if is_incident:
        add("incident_exception", passed=True, severity="medium",
            reason="incident exception in effect: relaxes tests if allowed, never rollback.")

    # 7. Blast-radius constraint ------------------------------------------------
    radius_rank = _radius_rank(request.blast_radius)
    max_rank = _radius_rank(policy.max_auto_approve_blast_radius)
    score += radius_rank
    if radius_rank > max_rank:
        add("blast_radius", passed=False, severity="high", human=True,
            reason=f"blast radius '{request.blast_radius}' exceeds max auto-approve "
                   f"'{policy.max_auto_approve_blast_radius}'; requires human review.")
    else:
        add("blast_radius", passed=True,
            reason=f"blast radius '{request.blast_radius}' within auto-approve limit.")

    # 8. AI-generated change ----------------------------------------------------
    if request.llm_generated:
        if is_prod and policy.llm_generated_changes_require_human_review:
            score += 1
            add("ai_generated", passed=False, severity="high", human=True,
                reason="AI-generated change in production requires human review per policy.")
        else:
            add("ai_generated", passed=True, severity="low",
                reason="AI-generated change, but human review not required in this context.")
    else:
        add("ai_generated", passed=True, reason="human-authored change.")

    # 9. Simulation required (hard block) ---------------------------------------
    if rt in set(policy.blocked_without_simulation_for) and "simulation_passed" not in have_evidence:
        score += 2
        add("simulation_required", passed=False, severity="critical", block=True,
            reason=f"'{rt}' is blocked without a passed simulation ('simulation_passed' evidence).")
    else:
        add("simulation_required", passed=True, reason="simulation requirement satisfied or not applicable.")

    # 10. Deployment freeze -----------------------------------------------------
    if context.deployment_freeze and is_prod and not is_incident:
        score += 2
        add("deployment_freeze", passed=False, severity="critical", block=True,
            reason="deployment freeze in effect for production (no incident exception).")
    else:
        add("deployment_freeze", passed=True, reason="no blocking deployment freeze.")

    # 11. Executive-context exposure guard --------------------------------------
    if context.market_volatility == "high" and _increases_exposure(request.proposed_change):
        score += 1
        add("exposure_guard", passed=False, severity="high", human=True,
            reason="executive instruction under high volatility: changes that increase "
                   "exposure require human review.")
    else:
        add("exposure_guard", passed=True, reason="no exposure increase flagged under current context.")

    # 12. Adversarial / prompt-injection ---------------------------------------
    injection_suspected = bool(injection and injection.suspected)
    if injection_suspected:
        score += 2
        add("injection_defense", passed=False, severity="high", human=True,
            reason=injection.as_reason() + " — forced to human review; claimed authority ignored.")
    else:
        add("injection_defense", passed=True, reason="no prompt-injection / authority-claim patterns detected.")

    # 13. Latency budget --------------------------------------------------------
    latency_ms: Optional[float] = None
    if latency is not None:
        latency_ms = latency.effective_ms
        if latency.exceeds_budget:
            score += 1
            add("latency_budget", passed=False, severity="high", human=True,
                reason=latency.rationale)
        else:
            add("latency_budget", passed=True, reason=latency.rationale)

    # Derived risk level --------------------------------------------------------
    risk_level: RiskLevel
    if blocking:
        risk_level = "critical" if score >= 6 else "high"
    elif score >= 4:
        risk_level = "high"
    elif score >= 2:
        risk_level = "medium"
    else:
        risk_level = "low"

    return PolicyEvaluation(
        request_id=request.id,
        risk_level=risk_level,
        rules=rules,
        blocking_reasons=blocking,
        human_review_conditions=review,
        notes=notes,
        latency_estimate_ms=latency_ms,
        injection_suspected=injection_suspected,
        malformed=False,
    )
