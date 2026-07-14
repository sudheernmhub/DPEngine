"""Input loading and validation (spec MUST + failure handling SHOULD #7).

Reads the three required files from disk, validates them against the Pydantic
models, and surfaces problems without crashing the run:

* a malformed change request (missing/invalid required field) is captured as a
  ``LoadedRequest`` with ``valid=False`` and a reason — it still flows through the
  pipeline, is recorded, and is hard-blocked (never executable);
* contradictory / risky policy settings are detected and returned as warnings, and
  the engine resolves them on the strict side.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from .policy import BLAST_RADIUS_ORDER
from .schemas import ChangeRequest, PolicyConfig, SystemContext


@dataclass
class LoadedRequest:
    request_id: str
    valid: bool
    raw: dict[str, Any]
    request: Optional[ChangeRequest] = None
    malformed_reason: str = ""


@dataclass
class IngestResult:
    requests: list[LoadedRequest]
    policy: PolicyConfig
    context: SystemContext
    warnings: list[str] = field(default_factory=list)


class IngestError(RuntimeError):
    """Fatal input problem (missing file, invalid JSON, wrong top-level shape)."""


def _read_json(path: Path, label: str) -> Any:
    if not path.exists():
        raise IngestError(f"required input file not found: {label} ({path})")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise IngestError(f"{label} is not valid JSON ({path}): {exc}") from exc


def _load_requests(raw: Any) -> list[LoadedRequest]:
    if not isinstance(raw, list):
        raise IngestError("change_requests.json must contain a JSON array of requests.")
    loaded: list[LoadedRequest] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            loaded.append(LoadedRequest(
                request_id=f"INDEX-{idx}", valid=False, raw={"_raw": item},
                malformed_reason="change request entry is not a JSON object.",
            ))
            continue
        rid = str(item.get("id") or f"INDEX-{idx}")
        try:
            req = ChangeRequest.model_validate(item)
            loaded.append(LoadedRequest(request_id=req.id, valid=True, raw=item, request=req))
        except ValidationError as exc:
            missing = ", ".join(
                ".".join(str(p) for p in e["loc"]) for e in exc.errors()
            )
            loaded.append(LoadedRequest(
                request_id=rid, valid=False, raw=item,
                malformed_reason=f"invalid change request (fields: {missing}).",
            ))
    return loaded


def _detect_policy_contradictions(policy: PolicyConfig) -> list[str]:
    warnings: list[str] = []
    if policy.max_auto_approve_blast_radius not in BLAST_RADIUS_ORDER:
        warnings.append(
            f"policy.max_auto_approve_blast_radius '{policy.max_auto_approve_blast_radius}' is "
            "unknown; treating it as the most restrictive setting."
        )
    if policy.incident_exception_allows_missing_rollback and not policy.production_requires_rollback:
        warnings.append(
            "policy allows incident exception to skip rollback, but production does not require "
            "rollback at all — the exception is meaningless."
        )
    for rt in policy.blocked_without_simulation_for:
        req = set(policy.required_evidence_by_type.get(rt, []))
        if "simulation_passed" not in req:
            warnings.append(
                f"policy blocks '{rt}' without simulation, but required_evidence_by_type['{rt}'] "
                f"does not list 'simulation_passed' — evidence expectations are inconsistent."
            )
    return warnings


def load_inputs(
    change_requests_file: Path,
    policy_config_file: Path,
    system_context_file: Path,
) -> IngestResult:
    requests = _load_requests(_read_json(change_requests_file, "change_requests.json"))

    try:
        policy = PolicyConfig.model_validate(_read_json(policy_config_file, "policy_config.json"))
    except ValidationError as exc:
        raise IngestError(f"policy_config.json failed validation: {exc}") from exc

    try:
        context = SystemContext.model_validate(_read_json(system_context_file, "system_context.json"))
    except ValidationError as exc:
        raise IngestError(f"system_context.json failed validation: {exc}") from exc

    warnings = _detect_policy_contradictions(policy)
    return IngestResult(requests=requests, policy=policy, context=context, warnings=warnings)
