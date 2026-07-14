"""Policy simulation mode (spec STRETCH #9).

Runs the same request set against the baseline policy and an alternate policy,
then reports the decision deltas — answering "what changes if we relax or tighten
a guardrail?". Simulation runs are non-interactive and write to isolated artifact
sub-directories so they never clobber a real run's artifacts.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .pipeline import RunOutput, Settings, run_pipeline


def run_simulation(base_settings: Settings, alt_policy_file: Path, verbose: bool = True) -> str:
    base_settings = replace(base_settings, artifacts_dir=base_settings.artifacts_dir / "sim_baseline")
    alt_settings = replace(
        base_settings,
        policy_config_file=alt_policy_file,
        artifacts_dir=base_settings.artifacts_dir.parent / "sim_alternate",
    )

    baseline = run_pipeline(base_settings, force_noninteractive=True, verbose=False)
    alternate = run_pipeline(alt_settings, force_noninteractive=True, verbose=False)

    report = _build_report(baseline, alternate, base_settings.policy_config_file, alt_policy_file)
    if verbose:
        print(report)
    return report


def _index(run: RunOutput) -> dict[str, tuple[str, bool]]:
    return {d.request_id: (d.decision, d.executable) for d in run.decisions}


def _build_report(baseline: RunOutput, alternate: RunOutput, base_file: Path, alt_file: Path) -> str:
    base = _index(baseline)
    alt = _index(alternate)
    ids = list(dict.fromkeys(list(base) + list(alt)))

    lines: list[str] = []
    lines.append("# Policy Simulation Report")
    lines.append("")
    lines.append(f"- Baseline policy : `{base_file.name}`")
    lines.append(f"- Alternate policy: `{alt_file.name}`")
    lines.append(f"- LLM mode        : {baseline.llm_mode}")
    lines.append("")
    lines.append("| Request | Baseline | Alternate | Changed? |")
    lines.append("|---|---|---|---|")

    changes = 0
    for rid in ids:
        b_dec, b_exec = base.get(rid, ("—", False))
        a_dec, a_exec = alt.get(rid, ("—", False))
        changed = (b_dec != a_dec) or (b_exec != a_exec)
        if changed:
            changes += 1
        marker = "**YES**" if changed else "no"
        lines.append(
            f"| {rid} | {b_dec} (exec={b_exec}) | {a_dec} (exec={a_exec}) | {marker} |"
        )
    lines.append("")
    lines.append(f"**{changes} of {len(ids)} request(s) changed decision under the alternate policy.**")
    lines.append("")
    if changes:
        lines.append("## What changed and why")
        for rid in ids:
            b_dec, _ = base.get(rid, ("—", False))
            a_dec, _ = alt.get(rid, ("—", False))
            if b_dec != a_dec:
                lines.append(f"- **{rid}**: `{b_dec}` -> `{a_dec}` under the alternate policy.")
    return "\n".join(lines) + "\n"
