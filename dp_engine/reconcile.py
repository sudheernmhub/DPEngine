"""Decision reconciliation (spec MUST #3).

The only place deterministic policy and LLM advice meet. Core invariant:
**deterministic blockers can never be overridden by the LLM**, and ambiguity /
low LLM confidence escalates rather than silently approving.

Precedence (most conservative wins):

1. malformed request or any deterministic blocking reason  -> ``block``
2. any deterministic human-review condition                -> ``human_review``
3. LLM risk not low, or low confidence, or LLM did not      -> ``human_review``
   recommend ``approve``
4. otherwise                                               -> ``auto_approve``
"""

from __future__ import annotations

from dataclasses import dataclass

from .schemas import Decision, LLMReview, PolicyEvaluation


@dataclass
class ReconResult:
    decision: Decision
    rationale: str


def _llm_note(llm: LLMReview) -> str:
    return (
        f"LLM: risk={llm.llm_risk_level}, confidence={llm.confidence}, "
        f"recommends={llm.recommended_action}"
        + (f"; key risks: {'; '.join(llm.key_risks[:3])}" if llm.key_risks else "")
    )


def reconcile(policy_eval: PolicyEvaluation, llm: LLMReview) -> ReconResult:
    # 1. Hard deterministic stops — LLM cannot clear these.
    if policy_eval.malformed or policy_eval.blocking_reasons:
        reasons = policy_eval.blocking_reasons or ["malformed change request"]
        rationale = (
            "BLOCK — deterministic policy blocker(s): "
            + "; ".join(reasons)
            + ". These are non-overridable. "
            + _llm_note(llm)
        )
        return ReconResult(decision="block", rationale=rationale)

    # 2. Deterministic human-review conditions.
    if policy_eval.human_review_conditions:
        rationale = (
            "HUMAN REVIEW — deterministic condition(s) prevent auto-approval: "
            + "; ".join(policy_eval.human_review_conditions)
            + ". "
            + _llm_note(llm)
        )
        return ReconResult(decision="human_review", rationale=rationale)

    # 3. LLM escalation: not clearly low-risk / high-confidence / approve.
    if (
        llm.llm_risk_level != "low"
        or llm.confidence == "low"
        or llm.recommended_action != "approve"
    ):
        rationale = (
            "HUMAN REVIEW — no deterministic blockers, but LLM review is not a "
            "confident low-risk approval. " + _llm_note(llm)
        )
        return ReconResult(decision="human_review", rationale=rationale)

    # 4. Clean on both sides -> auto-approve.
    rationale = (
        "AUTO-APPROVE — no deterministic blockers or review conditions "
        f"(deterministic risk={policy_eval.risk_level}); " + _llm_note(llm)
    )
    return ReconResult(decision="auto_approve", rationale=rationale)
