"""Minimal local web UI for the gateway (spec MUST #4: "simple local UI checkpoint").

Zero external dependencies — built on the Python standard library ``http.server`` —
so it starts with no extra installs. It runs the staged pipeline once at startup,
then renders a dashboard showing, per request: the deterministic policy result,
the advisory LLM review, the reconciled decision, the ordered stage history, and
(for anything routed to human review) approve / reject / request-evidence buttons.

A human action updates only the *executability* of a reviewed change — the machine
recommendation is preserved separately, exactly as in the CLI. Artifacts are
re-written after each human action.
"""

from __future__ import annotations

import html
import json
import threading
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from . import audit, explain
from .human_review import HumanReview
from .pipeline import Settings, run_pipeline
from .schemas import FinalDecision

_BADGE = {
    "auto_approve": ("#0a7d34", "#e6f4ea"),
    "human_review": ("#8a5a00", "#fdf2dc"),
    "block": ("#b3261e", "#fce8e6"),
}


class GatewayState:
    """Holds the current run and applies human-review actions in memory."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.lock = threading.Lock()
        self.llm_mode = "offline"
        self.model = settings.model
        self.warnings: list[str] = []
        self.decisions: list[FinalDecision] = []
        self.run()

    def run(self) -> None:
        with self.lock:
            out = run_pipeline(self.settings, force_noninteractive=True, verbose=False)
            self.decisions = out.decisions
            self.llm_mode = out.llm_mode
            self.warnings = out.warnings

    def apply_human(self, request_id: str, outcome: str, justification: str, reviewer: str) -> None:
        with self.lock:
            for fd in self.decisions:
                if fd.request_id == request_id and fd.decision == "human_review":
                    fd.human_review = HumanReview(
                        outcome=outcome,  # type: ignore[arg-type]
                        justification=justification,
                        reviewer=reviewer or "web-operator",
                        timestamp=datetime.now(timezone.utc).isoformat(),
                    )
                    # Machine judgment is preserved; only executability changes.
                    fd.executable = outcome == "approved"
            self._persist()

    def _persist(self) -> None:
        audit.atomic_write_json(
            self.settings.final_decisions_file,
            [d.model_dump() for d in self.decisions],
        )
        meta = {
            "llm_mode": self.llm_mode, "model": self.model,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "warnings": self.warnings,
        }
        audit.atomic_write_text(
            self.settings.decision_summary_file,
            explain.build_summary(self.decisions, meta),
        )


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def _esc(x) -> str:
    return html.escape(str(x))


def _badge(decision: str) -> str:
    fg, bg = _BADGE.get(decision, ("#333", "#eee"))
    label = {"auto_approve": "AUTO-APPROVE", "human_review": "HUMAN REVIEW", "block": "BLOCK"}.get(decision, decision)
    return f'<span class="badge" style="color:{fg};background:{bg}">{label}</span>'


def _card(fd: FinalDecision) -> str:
    pe = fd.policy_evaluation
    llm = fd.llm_review
    req = fd.request
    failed = [r for r in pe.rules if not r.passed]

    rules_html = "".join(
        f'<li><code>{_esc(r.rule)}</code> <em>({_esc(r.severity)})</em> — {_esc(r.reason)}</li>'
        for r in failed
    ) or "<li>none — all deterministic rules passed.</li>"

    risks_html = "".join(f"<li>{_esc(k)}</li>" for k in llm.key_risks) or "<li>none</li>"
    stages = " → ".join(_esc(s.stage) for s in fd.stage_history)

    human_html = ""
    if fd.human_review is not None:
        hr = fd.human_review
        human_html = (
            f'<div class="human"><strong>Human outcome:</strong> {_esc(hr.outcome)} '
            f'by {_esc(hr.reviewer)}'
            + (f' — {_esc(hr.justification)}' if hr.justification else "")
            + f' <span class="muted">(machine recommendation preserved: {_esc(fd.system_recommendation)})</span></div>'
        )

    action_html = ""
    if fd.decision == "human_review":
        action_html = f"""
        <form method="POST" action="/review" class="review">
          <input type="hidden" name="request_id" value="{_esc(fd.request_id)}"/>
          <input type="text" name="reviewer" placeholder="your name" />
          <input type="text" name="justification" placeholder="justification" class="just"/>
          <button name="outcome" value="approved" class="btn approve">Approve</button>
          <button name="outcome" value="rejected" class="btn reject">Reject</button>
          <button name="outcome" value="evidence_requested" class="btn evidence">Request evidence</button>
        </form>"""

    exec_badge = ('<span class="exec yes">EXECUTABLE</span>' if fd.executable
                  else '<span class="exec no">not executable</span>')

    return f"""
    <div class="cardwrap">
      <div class="cardhead">
        <div><span class="rid">{_esc(fd.request_id)}</span> {_esc(req.get('title',''))}</div>
        <div>{_badge(fd.decision)} {exec_badge}</div>
      </div>
      <div class="meta">{_esc(req.get('request_type',''))} · {_esc(req.get('service',''))} · env=
        {_esc(req.get('environment',''))} · blast={_esc(req.get('blast_radius',''))} ·
        deterministic risk=<strong>{_esc(pe.risk_level)}</strong> ·
        LLM risk={_esc(llm.llm_risk_level)}/{_esc(llm.confidence)} rec={_esc(llm.recommended_action)}</div>
      {human_html}
      {action_html}
      <details>
        <summary>Why? (policy rules, LLM concerns, reconciliation, stage history)</summary>
        <div class="cols">
          <div><h4>Hard rules that fired</h4><ul>{rules_html}</ul></div>
          <div><h4>LLM concerns (advisory)</h4><ul>{risks_html}</ul></div>
        </div>
        <h4>Reconciliation rationale</h4><p>{_esc(fd.rationale)}</p>
        <h4>Stage history</h4><p class="stages">{stages}</p>
      </details>
    </div>"""


def render_page(state: GatewayState) -> str:
    counts = {"auto_approve": 0, "human_review": 0, "block": 0}
    execs = 0
    for d in state.decisions:
        counts[d.decision] = counts.get(d.decision, 0) + 1
        execs += 1 if d.executable else 0
    cards = "".join(_card(d) for d in state.decisions)
    warn = ""
    if state.warnings:
        warn = '<div class="warn">' + "<br>".join("⚠ " + _esc(w) for w in state.warnings) + "</div>"

    return f"""<!doctype html><html><head><meta charset="utf-8"/>
<title>Deterministic Policy Engine</title>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<style>
 body{{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;margin:0;background:#f6f7f9;color:#1a1a1a}}
 header{{background:#111827;color:#fff;padding:18px 28px}}
 header h1{{margin:0;font-size:20px}} header .sub{{opacity:.8;font-size:13px;margin-top:4px}}
 .wrap{{max-width:960px;margin:0 auto;padding:24px}}
 .summary{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:18px}}
 .stat{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:10px 16px;font-size:14px}}
 .stat b{{font-size:20px;display:block}}
 .cardwrap{{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px 18px;margin-bottom:14px}}
 .cardhead{{display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:16px;font-weight:600}}
 .rid{{font-family:ui-monospace,Consolas,monospace;background:#eef;padding:1px 6px;border-radius:5px;font-size:13px}}
 .meta{{color:#555;font-size:13px;margin-top:6px}}
 .badge{{padding:2px 10px;border-radius:20px;font-size:12px;font-weight:700}}
 .exec{{font-size:12px;font-weight:700;margin-left:6px}} .exec.yes{{color:#0a7d34}} .exec.no{{color:#999}}
 details{{margin-top:10px}} summary{{cursor:pointer;color:#2563eb;font-size:13px}}
 .cols{{display:flex;gap:24px;flex-wrap:wrap}} .cols>div{{flex:1;min-width:260px}}
 h4{{margin:12px 0 4px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#374151}}
 ul{{margin:4px 0;padding-left:18px;font-size:13px}} li{{margin:3px 0}}
 code{{background:#f1f3f5;padding:1px 4px;border-radius:4px}}
 .stages{{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:#333}}
 .review{{margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
 .review input{{padding:6px 8px;border:1px solid #cbd5e1;border-radius:7px;font-size:13px}}
 .review .just{{flex:1;min-width:180px}}
 .btn{{border:0;border-radius:7px;padding:7px 12px;font-size:13px;font-weight:600;cursor:pointer;color:#fff}}
 .approve{{background:#0a7d34}} .reject{{background:#b3261e}} .evidence{{background:#8a5a00}}
 .human{{margin-top:8px;font-size:13px;background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;padding:8px 10px}}
 .muted{{color:#888}} .warn{{background:#fff8e1;border:1px solid #ffe08a;border-radius:8px;padding:8px 12px;font-size:13px;margin-bottom:14px}}
 .foot{{color:#888;font-size:12px;margin-top:20px}}
</style></head><body>
<header><h1>Deterministic Policy Engine — Operations Gateway</h1>
<div class="sub">LLM mode: <b>{_esc(state.llm_mode)}</b> · model: <code>{_esc(state.model)}</code> ·
AI advises, deterministic policy decides — blockers are non-overridable.</div></header>
<div class="wrap">
 {warn}
 <div class="summary">
   <div class="stat"><b>{len(state.decisions)}</b>requests</div>
   <div class="stat"><b>{counts['auto_approve']}</b>auto-approve</div>
   <div class="stat"><b>{counts['human_review']}</b>human review</div>
   <div class="stat"><b>{counts['block']}</b>blocked</div>
   <div class="stat"><b>{execs}</b>executable now</div>
 </div>
 {cards}
 <div class="foot">Artifacts written to <code>{_esc(state.settings.artifacts_dir)}</code>.
 Re-run the pipeline from the CLI with <code>python -m dp_engine</code>.</div>
</div></body></html>"""


def make_handler(state: GatewayState):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8") -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if self.path in ("/", "/index.html"):
                self._send(200, render_page(state))
            elif self.path == "/health":
                self._send(200, "ok", "text/plain")
            elif self.path == "/api/decisions":
                self._send(200, json.dumps([d.model_dump() for d in state.decisions], default=str),
                           "application/json")
            else:
                self._send(404, "not found", "text/plain")

        def do_POST(self):  # noqa: N802
            if self.path != "/review":
                self._send(404, "not found", "text/plain")
                return
            length = int(self.headers.get("Content-Length", 0))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
            rid = form.get("request_id", [""])[0]
            outcome = form.get("outcome", [""])[0]
            justification = form.get("justification", [""])[0]
            reviewer = form.get("reviewer", [""])[0]
            if rid and outcome in {"approved", "rejected", "evidence_requested"}:
                state.apply_human(rid, outcome, justification, reviewer)
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def log_message(self, *_args):  # silence default request logging
            return

    return Handler


def serve(settings: Settings, host: str = "127.0.0.1", port: int = 8137) -> None:
    state = GatewayState(settings)
    server = ThreadingHTTPServer((host, port), make_handler(state))
    url = f"http://{host}:{port}/"
    print(f"[gateway] LLM mode: {state.llm_mode} | model: {settings.model}")
    print(f"[gateway] web UI ready — open {url}")
    print("[gateway] Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[gateway] shutting down.")
        server.shutdown()
