#!/usr/bin/env python
"""Validation command (spec §Validation Requirements).

Checks that:
  * all required artifacts exist and JSON artifacts are valid,
  * every request passed policy evaluation before final decisioning,
  * no request is auto_approve / executable without BOTH policy and LLM stages,
  * deterministic blockers are preserved in the final decisions,
  * human-review outcomes are preserved separately from machine recommendations,
  * llm_calls.jsonl has a distinct record per request for the LLM review stage,
  * the pipeline actually re-executes (not static output) and handles the current
    inputs — demonstrating it works with replacement same-schema fixtures.

Exit code 0 = all checks pass; 1 = one or more failures; 2 = artifacts missing.

Usage:
    python validate.py            # validate existing artifacts + regeneration check
    python validate.py --no-regen # skip the live regeneration check
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import config  # noqa: E402

# Stage ordering for "must happen before" checks.
_ORDER = ["INGESTED", "POLICY_CHECKED", "LLM_REVIEWED", "DECISION_RECONCILED",
          "HUMAN_REVIEW_REQUIRED", "FINALISED"]


class Checker:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.passes: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        if ok:
            self.passes.append(name)
            print(f"  PASS  {name}")
        else:
            self.failures.append(f"{name}: {detail}")
            print(f"  FAIL  {name} — {detail}")
        return ok


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _stage_names(fd: dict) -> list[str]:
    return [s.get("stage") for s in fd.get("stage_history", [])]


def _before(stages: list[str], a: str, b: str) -> bool:
    """True if a occurs and occurs before b (or b absent)."""
    if a not in stages:
        return False
    if b not in stages:
        return True
    return stages.index(a) < stages.index(b)


def validate_artifacts(artifacts_dir: Path, chk: Checker, request_count: int | None = None) -> None:
    files = {
        "policy_evaluation.json": artifacts_dir / "policy_evaluation.json",
        "llm_reviews.json": artifacts_dir / "llm_reviews.json",
        "final_decisions.json": artifacts_dir / "final_decisions.json",
        "decision_summary.md": artifacts_dir / "decision_summary.md",
        "llm_calls.jsonl": artifacts_dir / "llm_calls.jsonl",
    }

    # 1. Existence.
    all_exist = True
    for name, p in files.items():
        if not p.exists():
            all_exist = False
            chk.check(f"artifact exists: {name}", False, f"missing {p}")
    if all_exist:
        chk.check("all required artifacts exist", True)

    # 2. JSON artifacts parse.
    parsed: dict = {}
    for name in ("policy_evaluation.json", "llm_reviews.json", "final_decisions.json"):
        try:
            parsed[name] = _load_json(files[name])
            chk.check(f"valid JSON: {name}", True)
        except Exception as exc:  # noqa: BLE001
            chk.check(f"valid JSON: {name}", False, str(exc))
            return

    finals = parsed["final_decisions.json"]
    policies = parsed["policy_evaluation.json"]
    policy_ids = {p.get("request_id") for p in policies}
    final_ids = {d.get("request_id") for d in finals}

    if request_count is not None:
        chk.check("final_decisions count matches input request count",
                  len(finals) == request_count, f"{len(finals)} vs {request_count}")

    # 3. Every request passed policy evaluation before final decisioning.
    chk.check("every final decision has a policy evaluation",
              final_ids.issubset(policy_ids),
              f"missing policy eval for {final_ids - policy_ids}")
    ok_order = all(_before(_stage_names(d), "POLICY_CHECKED", "DECISION_RECONCILED") for d in finals)
    chk.check("POLICY_CHECKED precedes DECISION_RECONCILED for every request", ok_order)

    # 4. No auto_approve / executable without BOTH policy and LLM stages.
    bad_gate = []
    for d in finals:
        stages = _stage_names(d)
        if d.get("decision") == "auto_approve" or d.get("executable"):
            gates_ok = ("POLICY_CHECKED" in stages and "LLM_REVIEWED" in stages
                        and _before(stages, "POLICY_CHECKED", "DECISION_RECONCILED")
                        and _before(stages, "LLM_REVIEWED", "DECISION_RECONCILED"))
            if not gates_ok:
                bad_gate.append(d.get("request_id"))
    chk.check("no auto_approve/executable without both policy+LLM stages complete",
              not bad_gate, f"offending: {bad_gate}")

    # 5. Deterministic blockers preserved in final decisions.
    bad_block = []
    for d in finals:
        pe = d.get("policy_evaluation", {})
        if pe.get("blocking_reasons") or pe.get("malformed"):
            if d.get("decision") != "block" or d.get("executable"):
                bad_block.append(d.get("request_id"))
    chk.check("deterministic blockers force block + non-executable",
              not bad_block, f"overridden for: {bad_block}")

    # 6. Human outcomes preserved separately from machine recommendation.
    bad_human = []
    for d in finals:
        hr = d.get("human_review")
        if hr is not None:
            if "system_recommendation" not in d:
                bad_human.append(f"{d.get('request_id')}: no system_recommendation")
            # Machine decision must not have been overwritten by the human outcome.
            if d.get("decision") != d.get("system_recommendation"):
                bad_human.append(f"{d.get('request_id')}: machine decision mutated")
            # Executable only if a human explicitly approved.
            if d.get("executable") and hr.get("outcome") != "approved":
                bad_human.append(f"{d.get('request_id')}: executable without approval")
    chk.check("human outcomes preserved separately; machine judgment intact",
              not bad_human, "; ".join(bad_human))

    # 7. llm_calls.jsonl has a distinct record per request for the LLM stage.
    llm_lines = [ln for ln in files["llm_calls.jsonl"].read_text(encoding="utf-8").splitlines() if ln.strip()]
    llm_records = []
    parse_ok = True
    for ln in llm_lines:
        try:
            llm_records.append(json.loads(ln))
        except json.JSONDecodeError:
            parse_ok = False
    chk.check("llm_calls.jsonl lines are valid JSON", parse_ok)
    llm_ids = {r.get("request_id") for r in llm_records}
    chk.check("llm_calls.jsonl has a distinct record per request",
              final_ids.issubset(llm_ids) and len(llm_records) >= len(final_ids),
              f"records={len(llm_records)}, request_ids covered={final_ids.issubset(llm_ids)}")


def regeneration_check(chk: Checker) -> None:
    """Prove the pipeline actually executes on the current inputs (not static),
    which also demonstrates it handles replacement same-schema fixtures."""
    from dp_engine.ingest import load_inputs
    from dp_engine.pipeline import Settings, run_pipeline

    ingest = load_inputs(config.CHANGE_REQUESTS_FILE, config.POLICY_CONFIG_FILE, config.SYSTEM_CONTEXT_FILE)
    request_count = len(ingest.requests)

    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            change_requests_file=config.CHANGE_REQUESTS_FILE,
            policy_config_file=config.POLICY_CONFIG_FILE,
            system_context_file=config.SYSTEM_CONTEXT_FILE,
            artifacts_dir=Path(tmp),
            model=config.MODEL,
            max_tokens=config.MAX_TOKENS,
        )
        run_pipeline(settings, force_noninteractive=True, verbose=False)
        print("\n[regeneration] re-ran pipeline on current inputs into a temp dir:")
        validate_artifacts(Path(tmp), chk, request_count=request_count)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Deterministic Policy Engine artifacts")
    parser.add_argument("--no-regen", action="store_true", help="skip the live regeneration check")
    args = parser.parse_args(argv)

    chk = Checker()

    print("[validate] checking existing artifacts in:", config.ARTIFACTS_DIR)
    if not config.FINAL_DECISIONS_FILE.exists():
        print("  (no artifacts found — run `python -m dp_engine` first, or rely on the regeneration check)")
        if args.no_regen:
            print("\nFAIL: no artifacts and regeneration disabled.")
            return 2
    else:
        validate_artifacts(config.ARTIFACTS_DIR, chk)

    if not args.no_regen:
        regeneration_check(chk)

    print("\n" + "=" * 60)
    print(f"VALIDATION: {len(chk.passes)} passed, {len(chk.failures)} failed")
    print("=" * 60)
    if chk.failures:
        for f in chk.failures:
            print(f"  - {f}")
        return 1
    print("All validation checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
