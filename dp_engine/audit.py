"""Audit-trail & artifact persistence (spec MUST #5, failure handling SHOULD #7).

All artifact writes are atomic (write to a temp file in the same directory, then
``os.replace``), so an interrupted run never leaves a half-written JSON artifact.
A per-request stage ledger (``_run_state.jsonl``) lets an interrupted run resume
and skip already-completed stages.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def atomic_write_text(path: Path, text: str) -> None:
    ensure_dir(path.parent)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, default=str))


def truncate(path: Path) -> None:
    ensure_dir(path.parent)
    path.write_text("", encoding="utf-8")


def append_jsonl(path: Path, record: dict) -> None:
    ensure_dir(path.parent)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")


def make_call_logger(path: Path) -> Callable[[dict], None]:
    """Return a function that appends one record per LLM review to ``path``."""
    def _log(record: dict) -> None:
        append_jsonl(path, record)
    return _log


# --------------------------------------------------------------------------- #
# Resume ledger
# --------------------------------------------------------------------------- #
def record_run_stage(path: Path, request_id: str, stage: str) -> None:
    append_jsonl(path, {
        "request_id": request_id,
        "stage": stage,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


def load_completed_stages(path: Path) -> dict[str, set[str]]:
    completed: dict[str, set[str]] = {}
    if not path.exists():
        return completed
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        completed.setdefault(rec.get("request_id", ""), set()).add(rec.get("stage", ""))
    return completed
