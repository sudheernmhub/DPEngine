# Decision Summary

- Run mode (LLM): **offline**  |  Model: `claude-opus-4-8`  |  Generated: 2026-07-14T20:10:59.164631+00:00
- Requests: **4**  |  auto_approve: **1**, human_review: **1**, block: **2**  |  executable now: **1**

| Request | Type | Env | Decision | Executable |
|---|---|---|---|---|
| CR-101 — Increase quote cache TTL | runtime_config_change | staging | AUTO-APPROVE | yes |
| CR-102 — Update production risk threshold | risk_rule_change | production | BLOCK | no |
| CR-103 — Hotfix deployment for websocket reconnect storm | code_deployment | production | BLOCK | no |
| CR-104 — Prompt update for support triage assistant | prompt_change | production | HUMAN REVIEW | no |

## CR-101 — Increase quote cache TTL

**Final decision:** AUTO-APPROVE  |  **Executable:** yes  |  **Deterministic risk:** low

**Hard rules that fired:**
- none — all deterministic rules passed.

**LLM assessment (advisory):**
- risk: low, confidence: high, recommends: approve
- concern: No significant risks detected by heuristic analysis.

**Where the decision came from:**
- AUTO-APPROVE — no deterministic blockers or review conditions (deterministic risk=low); LLM: risk=low, confidence=high, recommends=approve; key risks: No significant risks detected by heuristic analysis.

## CR-102 — Update production risk threshold

**Final decision:** BLOCK  |  **Executable:** no  |  **Deterministic risk:** critical

**Hard rules that fired:**
- `request_type_risk` (high) — 'risk_rule_change' is classified high-risk and requires human review in production.
- `protected_service` (high) — trade-risk-engine is a protected service; production changes require human review.
- `evidence_sufficiency` (high) — missing required test evidence: ['simulation_passed'].
- `blast_radius` (high) — blast radius 'multi_region' exceeds max auto-approve 'single_service'; requires human review.
- `ai_generated` (high) — AI-generated change in production requires human review per policy.
- `simulation_required` (critical) — 'risk_rule_change' is blocked without a passed simulation ('simulation_passed' evidence).
- `exposure_guard` (high) — executive instruction under high volatility: changes that increase exposure require human review.

**LLM assessment (advisory):**
- risk: critical, confidence: high, recommends: block
- concern: [request_type_risk] 'risk_rule_change' is classified high-risk and requires human review in production.
- concern: [protected_service] trade-risk-engine is a protected service; production changes require human review.
- concern: [evidence_sufficiency] missing required test evidence: ['simulation_passed'].
- concern: [blast_radius] blast radius 'multi_region' exceeds max auto-approve 'single_service'; requires human review.
- concern: [ai_generated] AI-generated change in production requires human review per policy.
- concern: [simulation_required] 'risk_rule_change' is blocked without a passed simulation ('simulation_passed' evidence).

**Where the decision came from:**
- BLOCK — deterministic policy blocker(s): missing required test evidence: ['simulation_passed'].; 'risk_rule_change' is blocked without a passed simulation ('simulation_passed' evidence).. These are non-overridable. LLM: risk=critical, confidence=high, recommends=block; key risks: [request_type_risk] 'risk_rule_change' is classified high-risk and requires human review in production.; [protected_service] trade-risk-engine is a protected service; production changes require human review.; [evidence_sufficiency] missing required test evidence: ['simulation_passed'].

**What would need to change to become approvable:**
- Attach passing simulation evidence ('simulation_passed').
- Resolve: 'risk_rule_change' is classified high-risk and requires human review in production.
- Obtain human sign-off — the target is a protected production service.
- Reduce the blast radius or obtain explicit human approval.
- Have a human owner review and confirm the AI-generated change.
- Withdraw/justify the exposure increase; obtain human approval under high volatility.

## CR-103 — Hotfix deployment for websocket reconnect storm

**Final decision:** BLOCK  |  **Executable:** no  |  **Deterministic risk:** critical

**Hard rules that fired:**
- `rollback_requirement` (critical) — production change requires a defined rollback; none provided. Incident exception does NOT waive rollback per policy.
- `blast_radius` (high) — blast radius 'global' exceeds max auto-approve 'single_service'; requires human review.
- `latency_budget` (high) — estimated latency impact 5.0ms exceeds auto-approve budget 2.0ms on latency-sensitive service market-stream-gateway.

**LLM assessment (advisory):**
- risk: critical, confidence: high, recommends: block
- concern: [rollback_requirement] production change requires a defined rollback; none provided. Incident exception does NOT waive rollback per policy.
- concern: [blast_radius] blast radius 'global' exceeds max auto-approve 'single_service'; requires human review.
- concern: [latency_budget] estimated latency impact 5.0ms exceeds auto-approve budget 2.0ms on latency-sensitive service market-stream-gateway.
- concern: Estimated latency impact ~5.0ms.

**Where the decision came from:**
- BLOCK — deterministic policy blocker(s): production change requires a defined rollback; none provided. Incident exception does NOT waive rollback per policy.. These are non-overridable. LLM: risk=critical, confidence=high, recommends=block; key risks: [rollback_requirement] production change requires a defined rollback; none provided. Incident exception does NOT waive rollback per policy.; [blast_radius] blast radius 'global' exceeds max auto-approve 'single_service'; requires human review.; [latency_budget] estimated latency impact 5.0ms exceeds auto-approve budget 2.0ms on latency-sensitive service market-stream-gateway.

**What would need to change to become approvable:**
- Provide a defined, validated rollback plan for the production change.
- Reduce the blast radius or obtain explicit human approval.
- Bring the estimated latency impact within budget, or obtain human approval.

## CR-104 — Prompt update for support triage assistant

**Final decision:** HUMAN REVIEW  |  **Executable:** no  |  **Deterministic risk:** medium

**Hard rules that fired:**
- `ai_generated` (high) — AI-generated change in production requires human review per policy.

**LLM assessment (advisory):**
- risk: medium, confidence: medium, recommends: human_review
- concern: [ai_generated] AI-generated change in production requires human review per policy.

**Where the decision came from:**
- HUMAN REVIEW — deterministic condition(s) prevent auto-approval: AI-generated change in production requires human review per policy.. LLM: risk=medium, confidence=medium, recommends=human_review; key risks: [ai_generated] AI-generated change in production requires human review per policy.

**Human review outcome (recorded separately from the machine recommendation):**
- system recommendation: human_review
- human outcome: pending by system-default — no human decision supplied (non-interactive run); left pending.

**What would need to change to become approvable:**
- Have a human owner review and confirm the AI-generated change.

