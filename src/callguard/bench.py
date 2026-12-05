"""Benchmarks: Layers 1-2 throughput first (milestone 7); the full benchmark is added in milestone 8."""

from __future__ import annotations

import json
import platform
import time
from pathlib import Path
from typing import Any

from callguard.models import CallRecord, PolicyPack
from callguard.pipeline import Pipeline
from callguard.state.memory_store import MemoryStateStore


def layers12_throughput(pack: PolicyPack, records: list[CallRecord], warmup: int = 20) -> dict[str, Any]:
    """Run Layers 1 and 2 (redaction, all checks, state commit) over ``records`` on one core.

    The pipeline is built once (check instances reused) and a short warm-up fills the caches.
    """
    from callguard.sampling import StratifiedSampler
    from callguard.sinks import SQLiteVerdictSink
    from callguard.state.sqlite_store import SQLiteStateStore

    sqlite = SQLiteStateStore()
    pipe = Pipeline(pack, MemoryStateStore(), None, StratifiedSampler(), SQLiteVerdictSink(sqlite.conn))
    for rec in records[:warmup]:
        pipe.phase1(rec)
    pipe.store = MemoryStateStore()
    per_call: list[float] = []
    t0 = time.perf_counter()
    for rec in records:
        c0 = time.perf_counter()
        pipe.phase1(rec)
        per_call.append((time.perf_counter() - c0) * 1000)
    wall = time.perf_counter() - t0
    per_call.sort()
    n = len(per_call)
    return {"calls": n, "wall_s": round(wall, 3), "calls_per_s": round(n / wall, 1),
            "latency_ms": {"p50": per_call[n // 2], "p95": per_call[int(n * 0.95)], "p99": per_call[min(n - 1, int(n * 0.99))]}}


def environment(pack: PolicyPack, backend: str, seed: int) -> dict[str, Any]:
    """The environment block printed with every benchmark."""
    return {"python": platform.python_version(), "os": platform.platform(), "cpu": platform.processor(),
            "policy_pack_version": pack.version, "judge_backend": backend, "data_seed": seed}


def write_bench(report: dict[str, Any], out_dir: str | Path) -> None:
    """Write ``bench.json``."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "bench.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
