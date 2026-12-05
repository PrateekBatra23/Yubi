"""Wiring: build a pipeline from a policy pack, the output directory and judge settings."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

from callguard.config import JudgeSettings
from callguard.ingest.loader import LoadResult, load_records, write_report
from callguard.judge import build_backend
from callguard.models import CallVerdict, PolicyPack, Route, RunSummary, Severity
from callguard.pipeline import Pipeline
from callguard.sampling import StratifiedSampler
from callguard.sinks import AlertSink, SQLiteVerdictSink, write_outputs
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


def run_audit(pack: PolicyPack, input_path: str, out: str | Path, js: JudgeSettings, fmt: str = "auto",
              strict: bool = False, judge: bool = True, policies_path: str = "") -> tuple[RunSummary, list[CallVerdict], LoadResult, list[str]]:
    """Load, audit and write every output file; returns (summary, verdicts, load result, self-check problems)."""
    res = load_records(input_path, format=fmt, strict=strict, pack=pack)
    pipe, store = build_pipeline(pack, out, js, judge_enabled=judge)
    summary = asyncio.run(pipe.run(res.records))
    summary.input_records, summary.dead_lettered = res.input_lines, len(res.dead_letters)
    verdicts = pipe.sink.all_verdicts()
    write_outputs(out, verdicts, res.dead_letters)
    write_report(res, out)
    store.conn.commit()
    d = Path(out)
    (d / "summary.json").write_text(summary.model_dump_json(indent=2), encoding="utf-8")
    meta: dict[str, Any] = {"input": str(input_path), "format": fmt, "policies": policies_path,
                            "judge_backend": pipe.judge.name if pipe.judge else None}
    (d / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    store.close()
    return summary, verdicts, res, self_check({r.call_id for r in res.records}, verdicts)


def fresh_state(out_dir: str | Path) -> None:
    """Delete out/state.db so a demo starts clean."""
    for name in ("state.db", "state.db-wal", "state.db-shm"):
        p = Path(out_dir) / name
        if p.exists():
            p.unlink()


__all__ = ["build_pipeline", "fresh_state", "self_check", "sqlite3"]
