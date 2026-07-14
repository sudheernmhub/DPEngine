"""Central configuration for the Deterministic Policy Engine.

All settings resolve from environment variables (loaded from a local ``.env``
file when present) with safe defaults. Nothing here is secret by default;
``.env`` is gitignored so a real ``ANTHROPIC_API_KEY`` never lands in version
control. Mirrors the AgentHub ``config.py`` convention.
"""

from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv is a hard dep, but stay import-safe for partial installs.
    from dotenv import load_dotenv
except Exception:  # noqa: BLE001
    def load_dotenv(*_args, **_kwargs):  # type: ignore
        return False

# The repository root is the directory that contains this file (the "DP Engine"
# folder). Input files live here; artifacts are written under ``artifacts/``.
PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

# --------------------------------------------------------------------------- #
# AI — matches AgentHub agents: blank key => deterministic offline mock.
# --------------------------------------------------------------------------- #
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-8")
MAX_TOKENS = int(os.environ.get("DP_MAX_TOKENS", "2000"))

# --------------------------------------------------------------------------- #
# Input files (the evaluator may replace these with equivalent fixtures).
# Overridable via env so tests / alternate fixtures can point elsewhere.
# --------------------------------------------------------------------------- #
CHANGE_REQUESTS_FILE = Path(
    os.environ.get("DP_CHANGE_REQUESTS", PROJECT_ROOT / "change_requests.json")
)
POLICY_CONFIG_FILE = Path(
    os.environ.get("DP_POLICY_CONFIG", PROJECT_ROOT / "policy_config.json")
)
SYSTEM_CONTEXT_FILE = Path(
    os.environ.get("DP_SYSTEM_CONTEXT", PROJECT_ROOT / "system_context.json")
)

# --------------------------------------------------------------------------- #
# Output artifacts.
# --------------------------------------------------------------------------- #
ARTIFACTS_DIR = Path(os.environ.get("DP_ARTIFACTS_DIR", PROJECT_ROOT / "artifacts"))

POLICY_EVALUATION_FILE = ARTIFACTS_DIR / "policy_evaluation.json"
LLM_REVIEWS_FILE = ARTIFACTS_DIR / "llm_reviews.json"
FINAL_DECISIONS_FILE = ARTIFACTS_DIR / "final_decisions.json"
DECISION_SUMMARY_FILE = ARTIFACTS_DIR / "decision_summary.md"
LLM_CALLS_FILE = ARTIFACTS_DIR / "llm_calls.jsonl"
RUN_STATE_FILE = ARTIFACTS_DIR / "_run_state.jsonl"

# Ordered list of the five required, evaluator-checked artifacts.
REQUIRED_ARTIFACTS = [
    POLICY_EVALUATION_FILE,
    LLM_REVIEWS_FILE,
    FINAL_DECISIONS_FILE,
    DECISION_SUMMARY_FILE,
    LLM_CALLS_FILE,
]
