"""Tests for the reconciliation layer — the AI-cannot-override-policy invariant."""

from __future__ import annotations

from dp_engine.reconcile import reconcile
from dp_engine.schemas import LLMReview, PolicyEvaluation


def _llm(risk="low", confidence="high", action="approve") -> LLMReview:
    return LLMReview(
        request_id="CR-X", llm_risk_level=risk, confidence=confidence,
        recommended_action=action, key_risks=[], required_followups=[],
        latency_risk_ms_estimate=None,
    )


def test_llm_cannot_override_deterministic_block():
    pe = PolicyEvaluation(request_id="CR-X", risk_level="critical",
                          blocking_reasons=["missing rollback"])
    # Even if the LLM enthusiastically approves, a hard block stands.
    result = reconcile(pe, _llm(risk="low", confidence="high", action="approve"))
    assert result.decision == "block"


def test_deterministic_review_condition_routes_to_human():
    pe = PolicyEvaluation(request_id="CR-X", risk_level="high",
                          human_review_conditions=["AI-generated change in production"])
    result = reconcile(pe, _llm(action="approve"))
    assert result.decision == "human_review"


def test_low_confidence_llm_escalates():
    pe = PolicyEvaluation(request_id="CR-X", risk_level="low")
    result = reconcile(pe, _llm(risk="low", confidence="low", action="approve"))
    assert result.decision == "human_review"


def test_high_llm_risk_escalates_even_when_policy_clean():
    pe = PolicyEvaluation(request_id="CR-X", risk_level="low")
    result = reconcile(pe, _llm(risk="high", confidence="high", action="approve"))
    assert result.decision == "human_review"


def test_llm_block_recommendation_escalates_not_blocks():
    # LLM cannot manufacture a hard block, but its concern escalates to human review.
    pe = PolicyEvaluation(request_id="CR-X", risk_level="low")
    result = reconcile(pe, _llm(risk="low", confidence="high", action="block"))
    assert result.decision == "human_review"


def test_clean_both_sides_auto_approves():
    pe = PolicyEvaluation(request_id="CR-X", risk_level="low")
    result = reconcile(pe, _llm(risk="low", confidence="high", action="approve"))
    assert result.decision == "auto_approve"
