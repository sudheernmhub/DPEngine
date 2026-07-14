"""The staged gateway pipeline — orchestration that ties every stage together.

Enforces the required state machine per request:

    INGESTED -> POLICY_CHECKED -> LLM_REVIEWED -> DECISION_RECONCILED
             -> HUMAN_REVIEW_REQUIRED (if applicable) -> FINALISED

and guarantees (via ``StageTracker.assert_executable_allowed``) that nothing is
marked ``auto_approve`` / ``executable`` before both the deterministic policy check
and the LLM review have completed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import audit, human_review, latency, policy, reconcile, sanitizer, state
from .ingest import IngestResult, LoadedRequest, load_inputs
from .llm_review import LLMReviewer
from .schemas import FinalDecision, LLMReview, LLMReviewRecord, PolicyEvaluation


@dataclass
class Settings:
    change_requests_file: Path
    policy_config_file: Path
    system_context_file: Path
    artifacts_dir: Path
    model: str
    max_tokens: int = 2000

    @property
    def policy_evaluation_file(self) -> Path:
        return self.artifacts_dir / "policy_evaluation.json"

    @property
    def llm_reviews_file(self) -> Path:
        return self.artifacts_dir / "llm_reviews.json"

    @property
    def final_decisions_file(self) -> Path:
        return self.artifacts_dir / "final_decisions.json"

    @property
    def decision_summary_file(self) -> Path:
        return self.artifacts_dir / "decision_summary.md"

    @property
    def llm_calls_file(self) -> Path:
        return self.artifacts_dir / "llm_calls.jsonl"

    @property
    def run_state_file(self) -> Path:
        return self.artifacts_dir / "_run_state.jsonl"


@dataclass
class Reconciled:
    loaded: LoadedRequest
    tracker: state.StageTracker
    policy_eval: PolicyEvaluation
    llm_review: LLMReview
    llm_mode: str
    decision: str
    rationale: str


@dataclass
class RunOutput:
    decisions: list[FinalDecision]
    warnings: list[str]
    llm_mode: str
    model: str
    ingest: IngestResult = field(default=None)  # type: ignore[assignment]


def _log(verbose: bool, msg: str) -> None:
    if verbose:
        print(msg)


def run_pipeline(
    settings: Settings,
    *,
    decisions_file: Optional[Path] = None,
    force_noninteractive: bool = False,
    resume: bool = False,
    verbose: bool = True,
) -> RunOutput:
    audit.ensure_dir(settings.artifacts_dir)

    ingested = load_inputs(
        settings.change_requests_file,
        settings.policy_config_file,
        settings.system_context_file,
    )
    if ingested.warnings:
        _log(verbose, "\n[ingest] policy warnings:")
        for w in ingested.warnings:
            _log(verbose, f"  - {w}")

    completed = audit.load_completed_stages(settings.run_state_file) if resume else {}
    if not resume:
        # Fresh run: start the incremental logs clean so records are distinct.
        audit.truncate(settings.llm_calls_file)
        audit.truncate(settings.run_state_file)

    log_call = audit.make_call_logger(settings.llm_calls_file)
    reviewer = LLMReviewer(settings.model, settings.max_tokens, log_call)

    _log(verbose, f"\n[gateway] LLM mode: {reviewer.mode}  |  model: {settings.model}")
    _log(verbose, f"[gateway] {len(ingested.requests)} change request(s) ingested.\n")

    reconciled: list[Reconciled] = []

    # ---- Stage 1-4 per request: INGESTED -> ... -> DECISION_RECONCILED ------- #
    for loaded in ingested.requests:
        tracker = state.StageTracker()
        rid = loaded.request_id
        tracker.advance(state.INGESTED, detail=f"loaded {rid}")

        if not loaded.valid or loaded.request is None:
            # Malformed: record, block, never executable — still passes both gates.
            pe = policy.evaluate_malformed(rid, loaded.malformed_reason, loaded.raw)
            tracker.advance(state.POLICY_CHECKED, detail="malformed input")
            audit.record_run_stage(settings.run_state_file, rid, state.POLICY_CHECKED)
            review = reviewer.malformed_review(rid, loaded.malformed_reason)
            tracker.advance(state.LLM_REVIEWED, detail="skipped (malformed)")
            audit.record_run_stage(settings.run_state_file, rid, state.LLM_REVIEWED)
            recon = reconcile.reconcile(pe, review)
            tracker.advance(state.DECISION_RECONCILED)
            _log(verbose, f"  {rid:<8} POLICY=malformed  LLM=skipped  -> {recon.decision.upper()}")
            reconciled.append(Reconciled(loaded, tracker, pe, review, reviewer.mode, recon.decision, recon.rationale))
            continue

        request = loaded.request

        # Stage 2: deterministic policy (with injection + heuristic latency signals).
        injection = sanitizer.scan_text(request.summary, request.title)
        latency_heuristic = latency.assess(request, ingested.policy, llm_estimate_ms=None)
        pe = policy.evaluate(
            request, ingested.policy, ingested.context,
            injection=injection, latency=latency_heuristic,
        )
        tracker.advance(state.POLICY_CHECKED,
                        detail=f"risk={pe.risk_level}, blockers={len(pe.blocking_reasons)}")
        audit.record_run_stage(settings.run_state_file, rid, state.POLICY_CHECKED)

        # Stage 3: structured LLM review (validated before use).
        review = reviewer.review(request, pe, ingested.context)
        tracker.advance(state.LLM_REVIEWED,
                        detail=f"risk={review.llm_risk_level}, action={review.recommended_action}")
        audit.record_run_stage(settings.run_state_file, rid, state.LLM_REVIEWED)

        # Fold the LLM's latency estimate into the budget check (worst-case wins).
        eff = latency.assess(request, ingested.policy, llm_estimate_ms=review.latency_risk_ms_estimate)
        pe.latency_estimate_ms = eff.effective_ms
        if eff.exceeds_budget and not pe.blocking_reasons:
            cond = f"latency estimate exceeds auto-approve budget ({eff.rationale})"
            if cond not in pe.human_review_conditions:
                pe.human_review_conditions.append(cond)

        # Stage 4: reconcile.
        recon = reconcile.reconcile(pe, review)
        tracker.advance(state.DECISION_RECONCILED)

        _log(verbose,
             f"  {rid:<8} POLICY risk={pe.risk_level:<8} blockers={len(pe.blocking_reasons)}  "
             f"LLM risk={review.llm_risk_level:<8} rec={review.recommended_action:<12} "
             f"-> {recon.decision.upper()}")

        reconciled.append(Reconciled(loaded, tracker, pe, review, reviewer.mode, recon.decision, recon.rationale))

    # ---- Stage 5: human review checkpoint for anything routed to human_review -- #
    pending_items = [
        human_review.PendingItem(
            request_id=r.loaded.request_id,
            title=str(r.loaded.raw.get("title", "")),
            system_recommendation=r.decision,
            rationale=r.rationale,
        )
        for r in reconciled if r.decision == "human_review"
    ]
    if pending_items:
        _log(verbose, f"\n[gateway] {len(pending_items)} request(s) routed to HUMAN REVIEW.")
    human_map = human_review.collect(
        pending_items,
        decisions_file=decisions_file,
        force_noninteractive=force_noninteractive,
    )

    # ---- Stage 6: finalize -> FINALISED, compute executable ------------------- #
    final_decisions: list[FinalDecision] = []
    review_records: list[LLMReviewRecord] = []
    policy_records: list[dict] = []

    for r in reconciled:
        rid = r.loaded.request_id
        hr = None
        if r.decision == "human_review":
            hr = human_map.get(rid)
            r.tracker.advance(state.HUMAN_REVIEW_REQUIRED,
                              detail=f"human outcome={hr.outcome if hr else 'pending'}")

        # Executable gate — machine judgment is never overwritten by the human;
        # the human outcome only gates whether a reviewed change may execute.
        executable = False
        if r.policy_eval.malformed or r.decision == "block":
            executable = False
        elif r.decision == "auto_approve":
            r.tracker.assert_executable_allowed()
            executable = True
        elif r.decision == "human_review":
            if hr is not None and hr.outcome == "approved":
                r.tracker.assert_executable_allowed()
                executable = True

        r.tracker.advance(state.FINALISED, detail=f"executable={executable}")

        fd = FinalDecision(
            request_id=rid,
            request=r.loaded.raw,
            policy_evaluation=r.policy_eval,
            llm_review=r.llm_review,
            llm_mode=r.llm_mode,  # type: ignore[arg-type]
            system_recommendation=r.decision,  # type: ignore[arg-type]
            decision=r.decision,  # type: ignore[arg-type]
            rationale=r.rationale,
            human_review=hr,
            executable=executable,
            stage_history=r.tracker.records,
        )
        final_decisions.append(fd)
        policy_records.append(r.policy_eval.model_dump())
        review_records.append(LLMReviewRecord(
            review=r.llm_review, mode=r.llm_mode, model=settings.model,  # type: ignore[arg-type]
        ))

    # ---- Persist artifacts ---------------------------------------------------- #
    from . import explain  # local import to avoid a cycle at module load

    audit.atomic_write_json(settings.policy_evaluation_file, policy_records)
    audit.atomic_write_json(settings.llm_reviews_file, [r.model_dump() for r in review_records])
    audit.atomic_write_json(settings.final_decisions_file, [d.model_dump() for d in final_decisions])
    meta = {
        "llm_mode": reviewer.mode,
        "model": settings.model,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warnings": ingested.warnings,
    }
    audit.atomic_write_text(settings.decision_summary_file, explain.build_summary(final_decisions, meta))

    return RunOutput(
        decisions=final_decisions,
        warnings=ingested.warnings,
        llm_mode=reviewer.mode,
        model=settings.model,
        ingest=ingested,
    )
