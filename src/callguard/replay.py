"""Feed finished calls as a live stream and measure arrival-to-verdict latency."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import numpy as np

from callguard.models import CallRecord, RunSummary
from callguard.pipeline import Pipeline, sort_key


def percentiles(values_ms: list[float]) -> dict[str, float]:
    """p50, p95, p99 of a list of latencies in milliseconds."""
    if not values_ms:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    p = np.percentile(np.asarray(values_ms), [50, 95, 99])
    return {"p50": float(p[0]), "p95": float(p[1]), "p99": float(p[2])}


async def replay(pipeline: Pipeline, records: list[CallRecord], rate: float, chronological: bool = False
                 ) -> tuple[RunSummary, dict[str, Any]]:
    """Deliver ``records`` at ``rate`` calls per second through ``run_stream``.

    Arrival is stamped when a call is put on the queue; the verdict time is stamped by the pipeline,
    so queueing behind slow calls is part of the measured latency.
    """
    if chronological:
        records = sorted(records, key=sort_key)
        records = sorted(records, key=lambda r: (r.started_at is None, r.started_at))
    queue: asyncio.Queue[CallRecord | None] = asyncio.Queue()
    arrival: dict[str, float] = {}

    async def produce() -> None:
        interval = 1.0 / rate if rate > 0 else 0.0
        t0 = time.perf_counter()
        for i, rec in enumerate(records):
            wait = t0 + i * interval - time.perf_counter()
            if wait > 0:
                await asyncio.sleep(wait)
            arrival[rec.call_id] = time.perf_counter()
            await queue.put(rec)
        await queue.put(None)

    async def stream() -> AsyncIterator[CallRecord]:
        while (rec := await queue.get()) is not None:
            yield rec

    start = time.perf_counter()
    producer = asyncio.create_task(produce())
    summary = await pipeline.run_stream(stream())
    await producer
    wall = time.perf_counter() - start
    lat = [(pipeline.completed[c] - t) * 1000 for c, t in arrival.items() if c in pipeline.completed]
    report = {"calls": len(records), "target_rate_per_s": rate, "wall_s": round(wall, 3),
              "achieved_rate_per_s": round(len(records) / wall, 2) if wall else 0.0,
              "arrival_to_verdict_ms": percentiles(lat), "late_reruns": summary.late_reruns,
              "order": "chronological" if chronological else "file"}
    return summary, report


def write_latency(report: dict[str, Any], out_dir: str | Path) -> None:
    """Write ``latency.json``."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "latency.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
