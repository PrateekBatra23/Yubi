"""Wiring: build a pipeline from a policy pack, the output directory and judge settings."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from callguard.config import JudgeSettings
from callguard.judge import build_backend
from callguard.models import CallVerdict, PolicyPack, Route, Severity
from callguard.pipeline import Pipeline
from callguard.sampling import StratifiedSampler
from callguard.sinks import AlertSink, SQLiteVerdictSink
from callguard.state.sqlite_store import SQLiteStateStore


def build_pipeline(pack: PolicyPack, out_dir: str | Path, judge: JudgeSettings | None = None,
                   judge_enabled: bool = True, streaming: bool = False, store: SQLiteStateStore | None = None
                   ) -> tuple[Pipeline, SQLiteStateStore]:
    """Create the state store (``out/state.db``), verdict sink, sampler and pipeline."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    js = judge or JudgeSettings()
    st = store or SQLiteStateStore(out / "state.db")
    backend = build_backend(js, out / "judge_cache.db") if judge_enabled else None
    pipe = Pipeline(
        pack, st, backend, StratifiedSampler(streaming=streaming), SQLiteVerdictSink(st.conn),
        judge_concurrency=js.concurrency, judge_mode=js.mode, max_policies_per_request=js.max_policies_per_request,
        min_confidence=js.min_confidence, judge_timeout_s=js.timeout_s, alerts=AlertSink(out / "alerts.jsonl"))
    return pipe, st


def self_check(valid_ids: set[str], verdicts: list[CallVerdict]) -> list[str]:
    """Run self-checks: every valid record has a verdict; every Critical violation reaches a human."""
    problems = []
    have = {v.call_id for v in verdicts}
    missing = sorted(valid_ids - have)
    if missing:
        problems.append(f"{len(missing)} valid record(s) have no verdict, e.g. {missing[:3]}")
    for v in verdicts:
        crit = any(f.outcome.value == "violation" and f.severity == Severity.CRITICAL for f in v.findings)
        if crit and v.route not in (Route.HUMAN_REVIEW, Route.ALERT):
            problems.append(f"{v.call_id}: Critical violation routed to {v.route.value}")
    return problems


def fresh_state(out_dir: str | Path) -> None:
    """Delete out/state.db so a demo starts clean."""
    for name in ("state.db", "state.db-wal", "state.db-shm"):
        p = Path(out_dir) / name
        if p.exists():
            p.unlink()


__all__ = ["build_pipeline", "fresh_state", "self_check", "sqlite3"]
