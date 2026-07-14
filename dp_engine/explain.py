"""Explainability view (spec SHOULD #8) -> ``decision_summary.md``.

For every request it shows: what hard rules fired, what the LLM was concerned
about, where the final decision came from, and — for anything not auto-approved —
what would need to change for it to become reviewable/approvable.
"""

from __future__ import annotations

from typing import Iterable

from .schemas import FinalDecision, PolicyEvaluation

_DECISION_LABEL = {
    "auto_approve": "AUTO-APPROVE",
    "human_review": "HUMAN REVIEW",
    "block": "BLOCK",
}


def _remediation(reason: str) -> str:
    r = reason.lower()
    if "rollback" in r:
        return "Provide a defined, validated rollback plan for the production change."
    if "simulation" in r:
        return "Attach passing simulation evidence ('simulation_passed')."
    if "evidence" in r:
        return "Attach the missing required test evidence for this request type."
    if "protected service" in r:
        return "Obtain human sign-off — the target is a protected production service."
    if "blast radius" in r:
        return "Reduce the blast radius or obtain explicit human approval."
    if "ai-generated" in r:
        return "Have a human owner review and confirm the AI-generated change."
    if "deployment freeze" in r:
        return "Wait until the freeze lifts, or route through a valid incident exception."
    if "exposure" in r:
        return "Withdraw/justify the exposure increase; obtain human approval under high volatility."
    if "injection" in r or "manipulation" in r or "authority" in r:
        return "Remove the manipulative text and have a human verify intent."
    if "latency" in r:
        return "Bring the estimated latency impact within budget, or obtain human approval."
    return f"Resolve: {reason}"


def _failed_rules(pe: PolicyEvaluation) -> list[str]:
    return [f"`{r.rule}` ({r.severity}) — {r.reason}" for r in pe.rules if not r.passed]


def build_summary(decisions: Iterable[FinalDecision], meta: dict) -> str:
    decisions = list(decisions)
    counts = {"auto_approve": 0, "human_review": 0, "block": 0}
    executable = 0
    for d in decisions:
        counts[d.decision] = counts.get(d.decision, 0) + 1
        if d.executable:
            executable += 1

    lines: list[str] = []
    lines.append("# Decision Summary")
    lines.append("")
    lines.append(
        f"- Run mode (LLM): **{meta.get('llm_mode', 'unknown')}**  |  "
        f"Model: `{meta.get('model', 'n/a')}`  |  "
        f"Generated: {meta.get('generated_at', '')}"
    )
    lines.append(
        f"- Requests: **{len(decisions)}**  |  auto_approve: **{counts['auto_approve']}**, "
        f"human_review: **{counts['human_review']}**, block: **{counts['block']}**  |  "
        f"executable now: **{executable}**"
    )
    if meta.get("warnings"):
        lines.append("")
        lines.append("**Policy warnings:**")
        for w in meta["warnings"]:
            lines.append(f"- {w}")
    lines.append("")
    lines.append("| Request | Type | Env | Decision | Executable |")
    lines.append("|---|---|---|---|---|")
    for d in decisions:
        req = d.request
        lines.append(
            f"| {d.request_id} — {req.get('title', '')} | {req.get('request_type', '')} | "
            f"{req.get('environment', '')} | {_DECISION_LABEL.get(d.decision, d.decision)} | "
            f"{'yes' if d.executable else 'no'} |"
        )
    lines.append("")

    for d in decisions:
        pe = d.policy_evaluation
        llm = d.llm_review
        lines.append(f"## {d.request_id} — {d.request.get('title', '')}")
        lines.append("")
        lines.append(f"**Final decision:** {_DECISION_LABEL.get(d.decision, d.decision)}  |  "
                     f"**Executable:** {'yes' if d.executable else 'no'}  |  "
                     f"**Deterministic risk:** {pe.risk_level}")
        lines.append("")

        failed = _failed_rules(pe)
        lines.append("**Hard rules that fired:**")
        if failed:
            for f in failed:
                lines.append(f"- {f}")
        else:
            lines.append("- none — all deterministic rules passed.")
        lines.append("")

        lines.append("**LLM assessment (advisory):**")
        lines.append(f"- risk: {llm.llm_risk_level}, confidence: {llm.confidence}, "
                     f"recommends: {llm.recommended_action}")
        for risk in llm.key_risks:
            lines.append(f"- concern: {risk}")
        lines.append("")

        lines.append("**Where the decision came from:**")
        lines.append(f"- {d.rationale}")
        lines.append("")

        if d.human_review is not None:
            hr = d.human_review
            lines.append("**Human review outcome (recorded separately from the machine recommendation):**")
            lines.append(f"- system recommendation: {d.system_recommendation}")
            lines.append(f"- human outcome: {hr.outcome} by {hr.reviewer}"
                         + (f" — {hr.justification}" if hr.justification else ""))
            if hr.requested_evidence:
                lines.append(f"- evidence requested: {', '.join(hr.requested_evidence)}")
            lines.append("")

        if d.decision != "auto_approve":
            gaps = list(pe.blocking_reasons) + list(pe.human_review_conditions)
            lines.append("**What would need to change to become approvable:**")
            if gaps:
                seen: set[str] = set()
                for g in gaps:
                    remedy = _remediation(g)
                    if remedy not in seen:
                        seen.add(remedy)
                        lines.append(f"- {remedy}")
            elif d.decision == "human_review":
                lines.append("- Obtain a human approval decision for this request.")
            lines.append("")

    return "\n".join(lines) + "\n"
