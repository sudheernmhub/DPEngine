# Terminal Output — Staged Gateway Run

Captured from a clean checkout. Shows every stage: policy evaluation, LLM review,
reconciliation, the human-review step, and the final executable decisions.

## 1. `python -m dp_engine` — full staged run (offline LLM mode, non-interactive)

Per request you can see: POLICY (deterministic risk + blocker count), LLM (advisory
risk + recommendation), and the reconciled decision (`-> ...`).

```text

[gateway] LLM mode: offline  |  model: claude-opus-4-8
[gateway] 4 change request(s) ingested.

  CR-101   POLICY risk=low      blockers=0  LLM risk=low      rec=approve      -> AUTO_APPROVE
  CR-102   POLICY risk=critical blockers=2  LLM risk=critical rec=block        -> BLOCK
  CR-103   POLICY risk=critical blockers=1  LLM risk=critical rec=block        -> BLOCK
  CR-104   POLICY risk=medium   blockers=0  LLM risk=medium   rec=human_review -> HUMAN_REVIEW

[gateway] 1 request(s) routed to HUMAN REVIEW.

========================================================================
FINAL EXECUTABLE DECISIONS
========================================================================
  CR-101   AUTO_APPROVE  [EXECUTABLE]  Increase quote cache TTL
  CR-102   BLOCK         [not executable]  Update production risk threshold
  CR-103   BLOCK         [not executable]  Hotfix deployment for websocket reconnect storm
  CR-104   HUMAN_REVIEW  [not executable]  Prompt update for support triage assistant
========================================================================
artifacts written to: C:\Users\Sudheer\AI\dp-engine\artifacts
```

## 2. Human-review step — approving CR-104 via a decisions file

CR-104 is routed to human review. Supplying an approval flips it to EXECUTABLE while
the machine recommendation (`human_review`) is preserved separately.

```text

[gateway] LLM mode: offline  |  model: claude-opus-4-8
[gateway] 4 change request(s) ingested.

  CR-101   POLICY risk=low      blockers=0  LLM risk=low      rec=approve      -> AUTO_APPROVE
  CR-102   POLICY risk=critical blockers=2  LLM risk=critical rec=block        -> BLOCK
  CR-103   POLICY risk=critical blockers=1  LLM risk=critical rec=block        -> BLOCK
  CR-104   POLICY risk=medium   blockers=0  LLM risk=medium   rec=human_review -> HUMAN_REVIEW

[gateway] 1 request(s) routed to HUMAN REVIEW.

========================================================================
FINAL EXECUTABLE DECISIONS
========================================================================
  CR-101   AUTO_APPROVE  [EXECUTABLE]  Increase quote cache TTL
  CR-102   BLOCK         [not executable]  Update production risk threshold
  CR-103   BLOCK         [not executable]  Hotfix deployment for websocket reconnect storm
  CR-104   HUMAN_REVIEW  [EXECUTABLE]  Prompt update for support triage assistant
========================================================================
artifacts written to: C:\Users\Sudheer\AI\dp-engine\artifacts
```

## 3. `python validate.py` — artifact & gate validation (+ live regeneration)

```text
[validate] checking existing artifacts in: C:\Users\Sudheer\AI\dp-engine\artifacts
  PASS  all required artifacts exist
  PASS  valid JSON: policy_evaluation.json
  PASS  valid JSON: llm_reviews.json
  PASS  valid JSON: final_decisions.json
  PASS  every final decision has a policy evaluation
  PASS  POLICY_CHECKED precedes DECISION_RECONCILED for every request
  PASS  no auto_approve/executable without both policy+LLM stages complete
  PASS  deterministic blockers force block + non-executable
  PASS  human outcomes preserved separately; machine judgment intact
  PASS  llm_calls.jsonl lines are valid JSON
  PASS  llm_calls.jsonl has a distinct record per request

[regeneration] re-ran pipeline on current inputs into a temp dir:
  PASS  all required artifacts exist
  PASS  valid JSON: policy_evaluation.json
  PASS  valid JSON: llm_reviews.json
  PASS  valid JSON: final_decisions.json
  PASS  final_decisions count matches input request count
  PASS  every final decision has a policy evaluation
  PASS  POLICY_CHECKED precedes DECISION_RECONCILED for every request
  PASS  no auto_approve/executable without both policy+LLM stages complete
  PASS  deterministic blockers force block + non-executable
  PASS  human outcomes preserved separately; machine judgment intact
  PASS  llm_calls.jsonl lines are valid JSON
  PASS  llm_calls.jsonl has a distinct record per request

============================================================
VALIDATION: 23 passed, 0 failed
============================================================
All validation checks passed.
```

## 4. `python -m pytest -q` — unit tests

```text
.....................                                                    [100%]
21 passed in 0.42s
```

## 5. `python -m dp_engine --simulate policy_config_strict.json` — policy simulation

```text
# Policy Simulation Report

- Baseline policy : `policy_config.json`
- Alternate policy: `policy_config_strict.json`
- LLM mode        : offline

| Request | Baseline | Alternate | Changed? |
|---|---|---|---|
| CR-101 | auto_approve (exec=True) | human_review (exec=False) | **YES** |
| CR-102 | block (exec=False) | block (exec=False) | no |
| CR-103 | block (exec=False) | block (exec=False) | no |
| CR-104 | human_review (exec=False) | human_review (exec=False) | no |

**1 of 4 request(s) changed decision under the alternate policy.**

## What changed and why
- **CR-101**: `auto_approve` -> `human_review` under the alternate policy.


[gateway] simulation report -> C:\Users\Sudheer\AI\dp-engine\artifacts\simulation_report.md
```
