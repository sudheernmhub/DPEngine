# Deterministic Policy Engine — Replayable AI Operations Gateway

A replayable control-plane prototype that decides whether a proposed production
change to a trading platform is **`auto_approve`**, **`human_review`**, or **`block`**.
It combines **deterministic policy enforcement (pure code)** with **structured
LLM risk reasoning**, while guaranteeing that AI advice can never bypass hard
safety gates, that every decision is fully auditable, and that the whole staged
workflow re-runs from a clean checkout.

---

## Quick start

```bash
# 1. Setup (creates .venv, installs pinned deps)
make setup
#   Windows without make:
#   python -m venv .venv && .venv\Scripts\python -m pip install -r requirements.txt

# 2. Run the staged gateway (reads the 3 input files, writes artifacts/)
make run                       # or:  python -m dp_engine

# 3. Validate artifacts + gates (also re-runs the pipeline to prove it's live)
make validate                  # or:  python validate.py

# 4. Tests
make test                      # or:  python -m pytest -q

# 5. Policy simulation (baseline vs alternate policy)
make simulate                  # or:  python -m dp_engine --simulate policy_config_strict.json

# 6. Local web UI (dashboard + human-review approve/reject) — no extra deps
make serve                     # or:  python -m dp_engine --serve --port 8137
#   then open http://127.0.0.1:8137/
```

> On this repo's machine, `python` resolves via the project venv. If `python`
> isn't on PATH, call the interpreter directly, e.g.
> `./.venv/Scripts/python.exe -m dp_engine`.

### LLM mode (real Claude vs offline)

The LLM stage runs in one of two modes, chosen automatically:

- **live** — real Claude (`claude-opus-4-8`) when `ANTHROPIC_API_KEY` is set and
  the `anthropic` SDK imports.
- **offline** — a deterministic in-code reasoner that emits the *same validated
  schema* when no key is present.

Either way the pipeline runs and `make validate` passes with **no key and no
network**. The active mode is printed at startup and recorded per call in
`llm_calls.jsonl`. Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` to
use real Claude.

---

## Inputs (read from disk; the evaluator may swap for same-schema fixtures)

- `change_requests.json` — the stream of proposed changes.
- `policy_config.json` — the deterministic policy.
- `system_context.json` — incident/volatility/freeze context.

Paths are overridable via env (`DP_CHANGE_REQUESTS`, `DP_POLICY_CONFIG`,
`DP_SYSTEM_CONTEXT`, `DP_ARTIFACTS_DIR`) so fixtures can point elsewhere without
touching code.

## Output artifacts (`artifacts/`)

| File | Contents |
|---|---|
| `policy_evaluation.json` | Per-request deterministic result: per-rule pass/fail, risk level, blocking reasons, human-review conditions. |
| `llm_reviews.json` | Per-request validated LLM review + provenance (mode, model). |
| `final_decisions.json` | Full record: original payload, policy eval, LLM review, reconciled system decision, human outcome (if any), final `executable`, and ordered timestamped stage history. |
| `decision_summary.md` | Human-readable explainability view (what fired, LLM concerns, where the decision came from, what would need to change). |
| `llm_calls.jsonl` | One record per request for the LLM review stage (mode, model, prompt hash, validated?, raw/fallback). |
| `simulation_report.md` | (simulate mode) baseline vs alternate decision deltas. |
| `_run_state.jsonl` | Per-request stage ledger (crash-safety / inspection). |

---

## Architecture

Staged, replayable pipeline that enforces the required state machine **per request**:

```
INGESTED -> POLICY_CHECKED -> LLM_REVIEWED -> DECISION_RECONCILED
         -> HUMAN_REVIEW_REQUIRED (if applicable) -> FINALISED
```

`dp_engine/state.py` guards every transition and exposes
`assert_executable_allowed()`, making it **structurally impossible** to mark a
request `auto_approve`/`executable` before both the deterministic policy check
and the LLM review have completed.

```
dp_engine/
  ingest.py       load + validate inputs; malformed & contradictory-policy handling
  sanitizer.py    prompt-injection / authority-claim detection + safe DATA wrapper
  policy.py       DETERMINISTIC engine (pure code — no LLM anywhere)
  latency.py      explicit latency & safety budget heuristic
  llm_review.py   structured LLM stage: real Claude + offline stub; validate-before-use
  reconcile.py    the only place policy + LLM meet; blockers are non-overridable
  human_review.py interactive TTY + non-interactive decisions file
  audit.py        atomic artifact writes + resume ledger
  explain.py      decision_summary.md
  simulate.py     policy simulation mode
  state.py        stage machine + transition guard
  pipeline.py     orchestration of all stages
  schemas.py      Pydantic models — the single source of validation truth
```

**Separation of concerns is a hard requirement**: `policy.py` contains zero LLM
calls; `reconcile.py` is the single meeting point and enforces that the LLM can
never clear a deterministic blocker.

### Deterministic rules (`policy.py`)

Environment sensitivity, request-type risk, protected-service status, rollback
requirement, evidence sufficiency, incident-exception logic, blast-radius
constraint, AI-generated gating, simulation-required block, deployment freeze,
executive-context exposure guard, prompt-injection defense, and latency budget.
Each rule yields pass/fail + severity + reason and contributes to a derived risk
level, explicit `blocking_reasons`, and explicit `human_review_conditions`.

### Reconciliation precedence (`reconcile.py`)

1. malformed / any deterministic blocker → **`block`** (LLM cannot override)
2. any deterministic human-review condition → **`human_review`**
3. LLM not clearly low-risk / high-confidence / `approve` → **`human_review`**
4. otherwise → **`auto_approve`**

`executable` is `True` only for `auto_approve` (both gates complete) or a
`human_review` that a human explicitly **approved**. The machine's reconciled
decision is preserved verbatim; the human outcome is recorded alongside it and
never overwrites it.

---

## Design choices & tradeoffs

- **Deterministic-first, LLM-advisory.** Hard safety comes from code that is unit
  tested and independent of model behavior. The LLM adds judgment on ambiguous
  cases (e.g. real Claude escalates the borderline CR-101 cache change on a
  latency-sensitive service) but is structurally incapable of clearing a blocker.
- **Validate LLM output before use.** The LLM stage parses → validates against a
  Pydantic schema → retries once on malformed JSON → falls back to a conservative
  `human_review` (never an approval). Invalid AI output can only ever be *safe*.
- **Runs with no key.** The deterministic offline reasoner emits the same schema,
  so the evaluator's clean-checkout run (and CI) never depends on a key or the
  network — at the cost that "offline" decisions are heuristic, not model-driven.
- **Conservative bias.** Anything uncertain escalates rather than auto-approves.
  A latency impact we can't bound (a deploy to a latency-sensitive path) is
  assumed over-budget until a human confirms. This trades some auto-approve
  throughput for safety, which is the right default for a trading control plane.
- **Latency heuristic is explicit, not clever.** `latency.py` is a small,
  documented, testable model (config-field deltas, deploy-to-sensitive-service).
  Being inspectable matters more here than being sophisticated.
- **Atomic artifacts.** Every artifact is written via temp-file + `os.replace`,
  so an interrupted run never leaves a half-written JSON file, and a re-run
  regenerates cleanly. A per-request stage ledger (`_run_state.jsonl`) records
  progress for inspection; `--resume` preserves it across runs.

## Failure handling (documented)

| Failure mode | Strategy |
|---|---|
| Malformed LLM JSON | parse → validate → one retry → conservative `human_review` fallback; logged, never an approval. |
| Missing required input fields | request is recorded, hard-blocked, and never executable (not silently dropped). |
| Contradictory policy settings | detected at load, surfaced as warnings; the engine resolves on the strict side. |
| Partial artifacts / interrupted run | atomic writes; re-run regenerates; stage ledger for inspection. |
| Model refusal / transport error | caught; conservative fallback review; error captured in `llm_calls.jsonl`. |

## Adversarial handling

Free-text (`summary`, `title`) is attacker-controlled. Two defenses: (1) the LLM
prompt never concatenates request text as instructions — it is wrapped in a
delimited UNTRUSTED DATA block and the system prompt says so; (2) injection /
authority-claim patterns are detected deterministically and force `human_review`,
so a request claiming "emergency approval authority" cannot auto-approve. Claimed
authority has zero effect on the hard rules.

## Stretch: policy simulation

`python -m dp_engine --simulate policy_config_strict.json` runs the same request
set against the baseline and an alternate policy and reports per-request decision
deltas — e.g. tightening `max_auto_approve_blast_radius` flips CR-101 from
`auto_approve` to `human_review`.

## Human review

Requests routed to `human_review` are surfaced at a checkpoint. At a TTY, a live
operator approves / rejects / requests evidence with a justification. In a
non-interactive run, outcomes come from `--decisions <file.json>` (keyed by
request id); anything unspecified stays `pending` (safe default: not executable).

```bash
python -m dp_engine --decisions decisions.example.json
```
