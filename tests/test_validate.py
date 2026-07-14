"""End-to-end pipeline + validation + state-machine guard tests (offline mode)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import config
from dp_engine import state
from dp_engine.pipeline import Settings, run_pipeline


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        change_requests_file=config.CHANGE_REQUESTS_FILE,
        policy_config_file=config.POLICY_CONFIG_FILE,
        system_context_file=config.SYSTEM_CONTEXT_FILE,
        artifacts_dir=tmp_path,
        model=config.MODEL,
        max_tokens=config.MAX_TOKENS,
    )
    base.update(overrides)
    return Settings(**base)


def test_full_pipeline_offline_produces_valid_artifacts(tmp_path):
    out = run_pipeline(_settings(tmp_path), force_noninteractive=True, verbose=False)
    assert out.llm_mode == "offline"
    for name in ("policy_evaluation.json", "llm_reviews.json", "final_decisions.json",
                 "decision_summary.md", "llm_calls.jsonl"):
        assert (tmp_path / name).exists(), name

    # Run the shipped validator's checks against these artifacts.
    import validate as v
    chk = v.Checker()
    v.validate_artifacts(tmp_path, chk, request_count=len(out.decisions))
    assert not chk.failures, chk.failures


def test_expected_sample_decisions(tmp_path):
    out = run_pipeline(_settings(tmp_path), force_noninteractive=True, verbose=False)
    by_id = {d.request_id: d for d in out.decisions}
    assert by_id["CR-101"].decision == "auto_approve"
    assert by_id["CR-101"].executable is True
    assert by_id["CR-102"].decision == "block"
    assert by_id["CR-103"].decision == "block"
    assert by_id["CR-104"].decision == "human_review"
    # Blocked / pending human review are not executable in a non-interactive run.
    assert by_id["CR-102"].executable is False
    assert by_id["CR-104"].executable is False


def test_human_approval_makes_reviewed_change_executable(tmp_path):
    decisions = {"CR-104": {"outcome": "approved", "justification": "reviewed by ML lead",
                            "reviewer": "alice"}}
    dfile = tmp_path / "decisions.json"
    dfile.write_text(json.dumps(decisions), encoding="utf-8")

    out = run_pipeline(_settings(tmp_path), decisions_file=dfile, verbose=False)
    cr104 = next(d for d in out.decisions if d.request_id == "CR-104")
    # Machine judgment preserved separately; human approval flips executability.
    assert cr104.system_recommendation == "human_review"
    assert cr104.decision == "human_review"
    assert cr104.human_review is not None and cr104.human_review.outcome == "approved"
    assert cr104.executable is True


def test_human_rejection_keeps_change_non_executable(tmp_path):
    decisions = {"CR-104": {"outcome": "rejected", "justification": "not now", "reviewer": "bob"}}
    dfile = tmp_path / "decisions.json"
    dfile.write_text(json.dumps(decisions), encoding="utf-8")
    out = run_pipeline(_settings(tmp_path), decisions_file=dfile, verbose=False)
    cr104 = next(d for d in out.decisions if d.request_id == "CR-104")
    assert cr104.executable is False


def test_state_guard_blocks_premature_executable():
    tracker = state.StageTracker()
    tracker.advance(state.INGESTED)
    tracker.advance(state.POLICY_CHECKED)
    # LLM_REVIEWED not reached yet -> must refuse to mark executable.
    with pytest.raises(state.StateTransitionError):
        tracker.assert_executable_allowed()


def test_state_guard_enforces_ordering():
    tracker = state.StageTracker()
    tracker.advance(state.INGESTED)
    with pytest.raises(state.StateTransitionError):
        tracker.advance(state.LLM_REVIEWED)  # skips POLICY_CHECKED
