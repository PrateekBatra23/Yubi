"""Benchmarks: Layers 1-2 throughput, the full pipeline, replay latency, memory and the judge cost model."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import subprocess
import time
import tracemalloc
from pathlib import Path
from typing import Any

import psutil

from callguard.judge.base import JudgeBackend, JudgeBatchRequest, JudgeBatchResponse
from callguard.judge.mock import MockJudge
from callguard.judge.prompts import build_prompt
from callguard.models import CallRecord, PolicyPack
from callguard.pipeline import Pipeline
from callguard.replay import percentiles, replay
from callguard.sampling import StratifiedSampler
from callguard.sinks import SQLiteVerdictSink
from callguard.state.sqlite_store import SQLiteStateStore

CALLS_PER_DAY = 100_000
CALLING_WINDOW_HOURS = 11
CHARS_PER_TOKEN = 4  # rough estimate; real tokenizer counts come from a real-judge run


def cpu_model() -> str:
    """The CPU model name (best effort)."""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def git_sha() -> str:
    """Commit SHA from GIT_SHA or ``git rev-parse`` (best effort)."""
    if os.environ.get("GIT_SHA"):
        return os.environ["GIT_SHA"]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5,
                              check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def environment(pack: PolicyPack, backend: str, model: str | None, seed: int) -> dict[str, Any]:
    """The environment block printed with every benchmark."""
    return {
        "cpu": cpu_model(), "cpu_cores": os.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "os": platform.platform(), "python": platform.python_version(),
        "runtime": "docker" if os.environ.get("CALLGUARD_IN_DOCKER") else "local",
        "judge_backend": backend, "judge_model": model, "policy_pack_version": pack.version, "data_seed": seed,
        "commit": git_sha(),
    }


def _pipeline(pack: PolicyPack, judge: JudgeBackend | None, **kw: Any) -> Pipeline:
    """A pipeline over an in-memory SQLite store and a no-sampling sampler."""
    store = SQLiteStateStore()
    return Pipeline(pack, store, judge, StratifiedSampler(rate=0.0, min_per_stratum=0), SQLiteVerdictSink(store.conn), **kw)


def layers12_throughput(pack: PolicyPack, records: list[CallRecord], warmup: int = 20) -> dict[str, Any]:
    """Layers 1 and 2 (redaction, all checks, state commit) over ``records`` on one core."""
    pipe = _pipeline(pack, None)
    for rec in records[:warmup]:
        pipe.phase1(rec)
    pipe.store = SQLiteStateStore()
    per_call: list[float] = []
    t0 = time.perf_counter()
    for rec in records:
        c0 = time.perf_counter()
        pipe.phase1(rec)
        per_call.append((time.perf_counter() - c0) * 1000)
    wall = time.perf_counter() - t0
    return {"calls": len(per_call), "wall_s": round(wall, 3), "calls_per_s": round(len(per_call) / wall, 1),
            "latency_ms": percentiles(per_call)}


class CountingJudge:
    """Wraps a backend and counts requests and estimated tokens (chars / 4)."""

    def __init__(self, inner: JudgeBackend) -> None:
        self.inner, self.name, self.model = inner, inner.name, inner.model
        self.requests = self.tokens_in = self.tokens_out = 0

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Count, then delegate."""
        system, user, _ = build_prompt(req)
        resp = await self.inner.judge(req)
        self.requests += 1
        self.tokens_in += (len(system) + len(user)) // CHARS_PER_TOKEN
        self.tokens_out += len(resp.model_dump_json()) // CHARS_PER_TOKEN
        return resp


def _every_call_off(pack: PolicyPack) -> PolicyPack:
    """A copy of the pack where no policy is judged on every call (the cheaper alternative)."""
    pols = [p.model_copy(update={"judge_scope": "triggered_or_sampled"}) for p in pack.policies]
    return pack.model_copy(update={"policies": pols})


def judge_cost(pack: PolicyPack, records: list[CallRecord], prices: tuple[float, float] | None) -> dict[str, Any]:
    """Requests and tokens per 100k calls for batched vs per-policy, with and without P10/P11 on every call."""
    out: dict[str, Any] = {"token_estimate": f"characters / {CHARS_PER_TOKEN}", "sample_calls": len(records)}
    scenarios = {
        "batched_p10_p11_every_call": (pack, "batched"),
        "per_policy_p10_p11_every_call": (pack, "per_policy"),
        "batched_triggered_or_sampled": (_every_call_off(pack), "batched"),
    }
    for name, (pk, mode) in scenarios.items():
        cj = CountingJudge(MockJudge())
        pipe = _pipeline(pk, cj, judge_mode=mode)
        asyncio.run(pipe.run(records))
        scale = CALLS_PER_DAY / len(records)
        row: dict[str, Any] = {"judged_call_rate": round(sum(1 for v in pipe.sink.all_verdicts() if any(int(x) == 3 for x in v.layers_run)) / len(records), 3),
               "requests_per_call": round(cj.requests / len(records), 3),
               "requests_per_100k": round(cj.requests * scale), "tokens_in_per_100k": round(cj.tokens_in * scale),
               "tokens_out_per_100k": round(cj.tokens_out * scale)}
        if prices:
            row["cost_per_100k"] = round(row["tokens_in_per_100k"] / 1e6 * prices[0] + row["tokens_out_per_100k"] / 1e6 * prices[1], 2)
        else:
            row["cost_per_100k"] = None
        out[name] = row
    return out


def full_benchmark(pack: PolicyPack, records: list[CallRecord], seed: int, judge: JudgeBackend | None = None,
                   prices: tuple[float, float] | None = None, replay_calls: int = 200, quick: bool = False
                   ) -> dict[str, Any]:
    """Run every benchmark and return the report (written as ``bench.json``)."""
    backend = judge or MockJudge()
    report: dict[str, Any] = {"environment": environment(pack, backend.name, backend.model, seed),
                              "calls_generated": len(records)}
    report["layers_1_2"] = layers12_throughput(pack, records)

    pipe = _pipeline(pack, backend)
    t0 = time.perf_counter()
    asyncio.run(pipe.run(records))
    wall = time.perf_counter() - t0
    rate = len(records) / wall
    report["full_pipeline"] = {
        "judge": backend.name, "calls": len(records), "wall_s": round(wall, 2), "calls_per_s": round(rate, 1),
        "calls_per_hour": round(rate * 3600), "seconds_for_100k_calls": round(CALLS_PER_DAY / rate),
        "per_call_latency_ms": percentiles(pipe.latencies_ms),
        "per_layer_latency_ms": {k: percentiles(v) for k, v in pipe.layer_samples.items() if v},
        "judge_requests": pipe.summary.judge_requests, "judge_errors": pipe.summary.judge_errors,
    }

    sample = records[: min(len(records), 150 if quick else 1000)]
    report["judge_cost_model"] = judge_cost(pack, sample, prices)

    tracemalloc.start()
    mem_pipe = _pipeline(pack, MockJudge())
    mem_n = min(len(records), 200 if quick else 2000)
    asyncio.run(mem_pipe.run(records[:mem_n]))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    report["peak_memory_mb"] = {"calls": mem_n, "tracemalloc_peak_mb": round(peak / 2**20, 1),
                                "process_rss_mb": round(psutil.Process().memory_info().rss / 2**20, 1)}

    rp = _pipeline(pack, backend)
    rp.sampler = StratifiedSampler(rate=0.05, streaming=True)
    _, lat = asyncio.run(replay(rp, records[:replay_calls], rate=100.0, chronological=True))
    report["replay"] = lat

    need_24h, need_window = CALLS_PER_DAY / 86400, CALLS_PER_DAY / (CALLING_WINDOW_HOURS * 3600)
    report["capacity"] = {
        "required_calls_per_s_24h": round(need_24h, 2), "required_calls_per_s_11h_window": round(need_window, 2),
        "layers_1_2_headroom_vs_window": round(report["layers_1_2"]["calls_per_s"] / need_window, 1),
        "full_pipeline_headroom_vs_window": round(rate / need_window, 1)}
    report["real_judge"] = "skipped: no provider configured (JUDGE_BACKEND=mock); projections use the mock only"
    return report


def scale_run(pack: PolicyPack, total: int, seed: int, judge: JudgeBackend | None = None, chunk: int = 10_000,
              work_dir: str | Path | None = None) -> dict[str, Any]:
    """Audit ``total`` generated calls end to end in chunks (bounded memory, file-backed state).

    Only audit time counts toward ``wall_s``; generation time is reported separately. One pipeline and
    one state store serve every chunk, as in a long-running worker.
    """
    import tempfile

    from callguard.synth.generator import generate

    d = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="callguard-scale-"))
    d.mkdir(parents=True, exist_ok=True)
    store = SQLiteStateStore(d / "state.db")
    pipe = Pipeline(pack, store, judge or MockJudge(), StratifiedSampler(rate=0.05), SQLiteVerdictSink(store.conn))
    proc = psutil.Process()
    peak_rss = proc.memory_info().rss
    gen_s = audit_s = 0.0
    done = 0
    while done < total:
        n = min(chunk, total - done)
        t0 = time.perf_counter()
        records, _ = generate(n, seed + done // chunk, "A")
        gen_s += time.perf_counter() - t0
        # chunk-local call IDs would collide across chunks: prefix them
        records = [r.model_copy(update={"call_id": f"k{done // chunk}-{r.call_id}",
                                        "borrower_id": f"k{done // chunk}-{r.borrower_id}" if r.borrower_id else None})
                   for r in records]
        t0 = time.perf_counter()
        asyncio.run(pipe.run(records))
        audit_s += time.perf_counter() - t0
        done += n
        peak_rss = max(peak_rss, proc.memory_info().rss)
    rate = total / audit_s
    return {"calls": total, "chunk": chunk, "wall_s": round(audit_s, 1), "generation_s": round(gen_s, 1),
            "calls_per_s": round(rate, 1), "calls_per_hour": round(rate * 3600),
            "seconds_for_100k_calls": round(CALLS_PER_DAY / rate), "peak_rss_mb": round(peak_rss / 2**20, 1),
            "verdicts_stored": pipe.sink.count(), "judge": pipe.judge.name if pipe.judge else None,
            "judge_requests": pipe.summary.judge_requests, "state_store": "sqlite file"}


def write_bench(report: dict[str, Any], out_dir: str | Path) -> None:
    """Write ``bench.json``."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "bench.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
