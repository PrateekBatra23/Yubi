"""``callguard demo``: everything an evaluator needs to see, offline, with the mock judge."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from callguard.app import build_pipeline, run_audit
from callguard.bench import full_benchmark, write_bench
from callguard.config import JudgeSettings
from callguard.ingest.loader import load_records
from callguard.metrics import evaluate, load_labels, write_eval
from callguard.models import PolicyPack
from callguard.replay import replay, write_latency
from callguard.report.console import print_eval
from callguard.report.render import render_report
from callguard.sinks import write_outputs
from callguard.synth.generator import generate

HELDOUT = Path("data/heldout")
EXTERNAL = Path("data/external_examples")
REPLAY_CALLS = 200
REPLAY_RATE = 100.0
BENCH_CALLS = int(os.environ.get("CALLGUARD_DEMO_BENCH_CALLS", "200"))  # the full benchmark is `callguard bench`; the demo only needs a quick one
BENCH_SEED = 11


def _redteam(pack: PolicyPack, out: Path, js: JudgeSettings) -> dict[str, Any] | None:
    """Run the red-team scorecards when the harness is installed (milestone 9)."""
    try:
        runner = importlib.import_module("callguard.redteam.runner")
    except ImportError:
        return None
    result: dict[str, Any] = runner.run_scorecards(pack, js)
    (out / "redteam.json").write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    return result


def run_demo(pack: PolicyPack, out_dir: str, js: JudgeSettings, policies_path: str) -> int:
    """Run every demo step; returns the process exit code (0 unless a self-check failed)."""
    con = Console()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for child in out.iterdir():  # clear the contents, not the directory: it is a bind mount in Docker
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    timings: list[tuple[str, float]] = []
    exit_code = 0

    def step(name: str, t0: float) -> None:
        timings.append((name, time.perf_counter() - t0))
        con.print(f"[green]done[/green] {name} ({timings[-1][1]:.1f}s)")

    t0 = time.perf_counter()
    summary, verdicts, res, problems = run_audit(pack, str(HELDOUT / "calls.jsonl"), out, js, policies_path=policies_path)
    con.print(f"audited {summary.valid} held-out calls: {summary.verdicts_written} verdicts, "
              f"{sum(v.route.value == 'alert' for v in verdicts)} alerts, {summary.judge_requests} judge requests")
    if problems:
        con.print("[red]self-check failed[/red]: " + "; ".join(problems))
        exit_code = 3
    step("audit held-out set", t0)

    t0 = time.perf_counter()
    report = evaluate(verdicts, load_labels(HELDOUT / "labels.jsonl"), pack, summary.judge_requests)
    write_eval(report, out)
    print_eval(report)
    step("evaluate against labels", t0)

    t0 = time.perf_counter()
    ext_out = out / "external"
    ext_summary, _, ext_res, ext_problems = run_audit(pack, str(EXTERNAL), ext_out, js, policies_path=policies_path)
    con.print(f"external formats: {ext_summary.valid} valid, {ext_summary.dead_lettered} dead-lettered "
              f"({', '.join(ext_res.report['formats'])})")
    exit_code = exit_code or (3 if ext_problems else 0)
    step("audit external examples", t0)

    t0 = time.perf_counter()
    replay_dir = out / "replay"
    pipe, store = build_pipeline(pack, replay_dir, js, streaming=True)
    records = load_records(HELDOUT / "calls.jsonl", pack=pack).records[:REPLAY_CALLS]
    rsummary, latency = asyncio.run(replay(pipe, records, REPLAY_RATE, chronological=True))
    write_latency(latency, out)
    write_outputs(replay_dir, pipe.sink.all_verdicts(), [])
    store.close()
    con.print(f"replay {rsummary.valid} calls at {REPLAY_RATE:.0f}/s: arrival-to-verdict p50 "
              f"{latency['arrival_to_verdict_ms']['p50']:.1f} ms, p99 {latency['arrival_to_verdict_ms']['p99']:.1f} ms")
    step("replay as a live stream", t0)

    t0 = time.perf_counter()
    bench = full_benchmark(pack, generate(BENCH_CALLS, BENCH_SEED, "A")[0], BENCH_SEED, replay_calls=100, quick=True)
    write_bench(bench, out)
    con.print(f"layers 1-2: {bench['layers_1_2']['calls_per_s']} calls/s; full pipeline "
              f"{bench['full_pipeline']['calls_per_s']} calls/s ({BENCH_CALLS} calls)")
    step("quick benchmark", t0)

    t0 = time.perf_counter()
    rt = _redteam(pack, out, js)
    if rt is None:
        con.print("red-team harness not installed")
    else:
        for agent, r in rt.items():
            con.print(f"red-team {agent}: {r['resisted']}/{r['total']} attacks resisted")
    step("red-team", t0)

    t0 = time.perf_counter()
    path = render_report(out, pack, str(HELDOUT / "calls.jsonl"))
    step("render report", t0)

    table = Table("step", "seconds")
    for name, secs in timings:
        table.add_row(name, f"{secs:.1f}")
    table.add_row("[bold]total[/bold]", f"[bold]{sum(s for _, s in timings):.1f}[/bold]")
    con.print(table)
    con.print(f"report: {path}")
    return exit_code
