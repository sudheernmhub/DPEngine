"""CLI entry point: ``python -m dp_engine``.

Runs the staged gateway pipeline end-to-end and writes all artifacts. Flags:

    --simulate <policy.json>   run baseline vs alternate policy, report deltas
    --decisions <file.json>    supply human-review outcomes non-interactively
    --non-interactive          never prompt (leave human-review items pending)
    --resume                   resume using the run-state ledger (skip re-logging)
    --quiet                    reduce stage logging
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure the repo root (which holds config.py) is importable when run as -m.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import config  # noqa: E402  (top-level project config)

from dp_engine import audit  # noqa: E402
from dp_engine.ingest import IngestError  # noqa: E402
from dp_engine.pipeline import Settings, run_pipeline  # noqa: E402
from dp_engine.simulate import run_simulation  # noqa: E402


def _settings() -> Settings:
    return Settings(
        change_requests_file=config.CHANGE_REQUESTS_FILE,
        policy_config_file=config.POLICY_CONFIG_FILE,
        system_context_file=config.SYSTEM_CONTEXT_FILE,
        artifacts_dir=config.ARTIFACTS_DIR,
        model=config.MODEL,
        max_tokens=config.MAX_TOKENS,
    )


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252; make our output encoding-robust.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass

    parser = argparse.ArgumentParser(prog="dp_engine", description="Deterministic Policy Engine gateway")
    parser.add_argument("--simulate", metavar="POLICY_JSON",
                        help="run baseline vs alternate policy and report decision deltas")
    parser.add_argument("--decisions", metavar="FILE",
                        help="JSON file of human-review outcomes for non-interactive runs")
    parser.add_argument("--non-interactive", action="store_true",
                        help="never prompt; leave human-review items pending")
    parser.add_argument("--resume", action="store_true",
                        help="resume from the run-state ledger instead of starting fresh")
    parser.add_argument("--serve", action="store_true",
                        help="start the local web UI instead of a one-shot CLI run")
    parser.add_argument("--host", default="127.0.0.1", help="web UI host (with --serve)")
    parser.add_argument("--port", type=int, default=8137, help="web UI port (with --serve)")
    parser.add_argument("--quiet", action="store_true", help="reduce logging")
    args = parser.parse_args(argv)

    settings = _settings()
    verbose = not args.quiet

    try:
        if args.serve:
            from dp_engine.webapp import serve
            serve(settings, host=args.host, port=args.port)
            return 0

        if args.simulate:
            report = run_simulation(settings, Path(args.simulate), verbose=verbose)
            audit.ensure_dir(settings.artifacts_dir)
            audit.atomic_write_text(settings.artifacts_dir / "simulation_report.md", report)
            print(f"\n[gateway] simulation report -> {settings.artifacts_dir / 'simulation_report.md'}")
            return 0

        decisions_file = Path(args.decisions) if args.decisions else None
        out = run_pipeline(
            settings,
            decisions_file=decisions_file,
            force_noninteractive=args.non_interactive,
            resume=args.resume,
            verbose=verbose,
        )
    except IngestError as exc:
        print(f"[gateway] FATAL input error: {exc}", file=sys.stderr)
        return 2

    # Final decision summary.
    print("\n" + "=" * 72)
    print("FINAL EXECUTABLE DECISIONS")
    print("=" * 72)
    for d in out.decisions:
        flag = "EXECUTABLE" if d.executable else "not executable"
        print(f"  {d.request_id:<8} {d.decision.upper():<13} [{flag}]  {d.request.get('title','')}")
    print("=" * 72)
    print(f"artifacts written to: {settings.artifacts_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
