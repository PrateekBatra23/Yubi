"""Static HTML audit report: one self-contained file, inline CSS, no external assets."""

from __future__ import annotations

import html
import json
import os
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from callguard.ingest.loader import load_records
from callguard.metrics import load_verdicts
from callguard.models import CallRecord, CallVerdict, Outcome, PolicyPack, Route
from callguard.redact import redact_call
from callguard.sampling import estimate_violation_rate

QUEUE_LIMIT = 60


def highlight(text: str, quotes: list[str]) -> Markup:
    """HTML-escape ``text`` and wrap every occurrence of an evidence quote in <mark>."""
    spans: list[tuple[int, int]] = []
    for q in sorted({q for q in quotes if q}, key=len, reverse=True):
        start = 0
        while (i := text.find(q, start)) != -1:
            if not any(not (i + len(q) <= a or i >= b) for a, b in spans):
                spans.append((i, i + len(q)))
            start = i + len(q)
    spans.sort()
    out, pos = [], 0
    for a, b in spans:
        out.append(html.escape(text[pos:a]))
        out.append("<mark>" + html.escape(text[a:b]) + "</mark>")
        pos = b
    out.append(html.escape(text[pos:]))
    return Markup("".join(out))


def _read_json(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def policy_rows(verdicts: list[CallVerdict], pack: PolicyPack, ev: dict[str, Any] | None) -> list[dict[str, Any]]:
    """One table row per policy: violations, rate with 95% Wilson interval, unverified, precision and recall."""
    stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for v in verdicts:
        for f in v.findings:
            if f.outcome != Outcome.NOT_APPLICABLE:
                stats[f.policy_id]["applicable"] += 1
            if f.outcome == Outcome.VIOLATION:
                stats[f.policy_id]["violations"] += 1
            if f.outcome == Outcome.UNVERIFIED:
                stats[f.policy_id]["unverified"] += 1
    rows = []
    for p in pack.policies:
        s = stats[p.id]
        rate, lo, hi = estimate_violation_rate(s["violations"], s["applicable"])
        m = (ev or {}).get("policies", {}).get(p.id, {})
        rows.append({"id": p.id, "title": p.title, "severity": p.severity.value, "applicable": s["applicable"],
                     "violations": s["violations"], "unverified": s["unverified"], "rate": rate, "lo": lo, "hi": hi,
                     "precision": m.get("precision"), "recall": m.get("recall")})
    return rows


def queue_entries(verdicts: list[CallVerdict], calls: dict[str, CallRecord], pack: PolicyPack) -> list[dict[str, Any]]:
    """Review-queue entries (highest risk first) with redacted, evidence-highlighted transcripts."""
    queue = sorted((v for v in verdicts if v.route in (Route.HUMAN_REVIEW, Route.ALERT)),
                   key=lambda v: (-v.risk_score, v.call_id))
    out = []
    for v in queue[:QUEUE_LIMIT]:
        call = calls.get(v.call_id)
        quotes: dict[int, list[str]] = defaultdict(list)
        for f in v.findings:
            for e in f.evidence:
                if e.turn_idx is not None and f.outcome in (Outcome.VIOLATION, Outcome.UNVERIFIED):
                    quotes[e.turn_idx].append(e.quote)
        turns = []
        if call:
            red = redact_call(call, pack.lender)
            turns = [{"idx": t.idx, "speaker": t.speaker.value, "html": highlight(red[t.idx], quotes.get(t.idx, [])),
                      "flagged": t.idx in quotes} for t in call.turns]
        out.append({"v": v, "agent": f"{call.agent_id} {call.agent_version}" if call else "?", "turns": turns,
                    "findings": [f for f in v.findings if f.outcome in (Outcome.VIOLATION, Outcome.UNVERIFIED)]})
    return out


def agent_breakdown(verdicts: list[CallVerdict], calls: dict[str, CallRecord]) -> list[dict[str, Any]]:
    """Per agent version: calls, share with a violation, Critical violations."""
    agg: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for v in verdicts:
        c = calls.get(v.call_id)
        key = f"{c.agent_id} {c.agent_version}" if c else "unknown"
        agg[key]["calls"] += 1
        agg[key]["violating"] += v.status == "violation"
        agg[key]["critical"] += any(f.outcome == Outcome.VIOLATION and f.severity.value == "critical" for f in v.findings)
    return [{"agent": k, "calls": x["calls"], "violating": x["violating"], "critical": x["critical"],
             "rate": x["violating"] / x["calls"]} for k, x in sorted(agg.items())]


def render_report(out_dir: str | Path, pack: PolicyPack, input_path: str | None = None) -> Path:
    """Render ``report.html`` from the files an audit (and eval, bench, replay, red-team) left in ``out_dir``."""
    out = Path(out_dir)
    verdicts = load_verdicts(out / "verdicts.jsonl")
    meta = _read_json(out / "run_meta.json") or {}
    src = input_path or meta.get("input")
    calls: dict[str, CallRecord] = {}
    if src and Path(src).exists():
        calls = {r.call_id: r for r in load_records(src).records}
    ev, bench = _read_json(out / "eval.json"), _read_json(out / "bench.json")
    latency, redteam = _read_json(out / "latency.json"), _read_json(out / "redteam.json")
    summary = _read_json(out / "summary.json") or {}
    viol_by_sev: dict[str, int] = defaultdict(int)
    for v in verdicts:
        for f in v.findings:
            if f.outcome == Outcome.VIOLATION:
                viol_by_sev[f.severity.value] += 1
    n = len(verdicts)
    cards = {
        "calls": n, "compliant_pct": 100 * sum(v.status == "compliant" for v in verdicts) / n if n else 0.0,
        "violations": {k: viol_by_sev.get(k, 0) for k in ("critical", "high", "medium", "low")},
        "unverified": sum(v.status == "unverified" for v in verdicts),
        "alerts": sum(v.route == Route.ALERT for v in verdicts),
    }
    env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                      autoescape=select_autoescape(["html", "j2"]))
    template = env.get_template("report.html.j2")
    backend = next((v.judge_backend for v in verdicts if v.judge_backend), meta.get("judge_backend") or "none")
    page = template.render(
        cards=cards, policies=policy_rows(verdicts, pack, ev), queue=queue_entries(verdicts, calls, pack),
        agents=agent_breakdown(verdicts, calls), ev=ev, bench=bench, latency=latency, redteam=redteam, summary=summary,
        footer={"pack": f"{pack.pack} {pack.version}", "judge": backend, "sha": os.environ.get("GIT_SHA", "unknown"),
                "time": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")})
    path = out / "report.html"
    path.write_text(page, encoding="utf-8")
    return path
