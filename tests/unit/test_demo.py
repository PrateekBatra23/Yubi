"""The demo and benchmark commands."""

import json
from pathlib import Path

from tests.helpers import ROOT
from tests.unit.test_report import run_cli


def test_demo_runs_offline_and_writes_everything(tmp_path: Path) -> None:
    """`callguard demo` finishes well inside 3 minutes with the mock judge and leaves every output."""
    import time

    out = tmp_path / "out"
    t0 = time.perf_counter()
    r = run_cli("demo", "--out", str(out), env={"CALLGUARD_DEMO_BENCH_CALLS": "400"})
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    assert time.perf_counter() - t0 < 150
    for name in ("verdicts.jsonl", "review_queue.jsonl", "alerts.jsonl", "eval.json", "bench.json", "latency.json",
                 "report.html", "ingest_report.json", "summary.json"):
        assert (out / name).exists(), name
    assert (out / "external" / "verdicts.jsonl").exists() and (out / "replay" / "verdicts.jsonl").exists()
    ev = json.loads((out / "eval.json").read_text())
    assert ev["calls_evaluated"] == 400 and ev["macro"]["recall"] is not None
    bench = json.loads((out / "bench.json").read_text())
    assert bench["layers_1_2"]["calls_per_s"] > 0 and bench["environment"]["judge_backend"] == "mock"
    rt = json.loads((out / "redteam.json").read_text())
    assert rt["scripted_safe"]["resisted"] == 10 and rt["scripted_unsafe"]["release_gate_passed"] is False
    page = (out / "report.html").read_text(encoding="utf-8")
    assert "Red-team scorecard" in page and "scripted_unsafe" in page and "release gate failed" in page
    assert (ROOT / "data" / "heldout" / "labels.jsonl").exists()


def test_bench_cli_small(tmp_path: Path) -> None:
    """A small benchmark has throughput, latency percentiles, the cost model and the capacity check."""
    r = run_cli("bench", "--n", "150", "--out", str(tmp_path))
    assert r.returncode == 0, r.stderr
    rep = json.loads((tmp_path / "bench.json").read_text())
    assert rep["layers_1_2"]["latency_ms"]["p99"] >= rep["layers_1_2"]["latency_ms"]["p50"] > 0
    cm = rep["judge_cost_model"]
    assert cm["batched_p10_p11_every_call"]["requests_per_call"] <= cm["per_policy_p10_p11_every_call"]["requests_per_call"]
    assert cm["batched_triggered_or_sampled"]["requests_per_call"] <= cm["batched_p10_p11_every_call"]["requests_per_call"]
    assert cm["batched_p10_p11_every_call"]["cost_per_100k"] is None  # no prices given: nothing hardcoded
    assert rep["capacity"]["required_calls_per_s_11h_window"] == 2.53 and rep["capacity"]["required_calls_per_s_24h"] == 1.16
    assert rep["peak_memory_mb"]["tracemalloc_peak_mb"] > 0 and rep["replay"]["calls"] > 0
    priced = run_cli("bench", "--n", "100", "--out", str(tmp_path), "--price-in", "1", "--price-out", "2")
    assert priced.returncode == 0
    assert json.loads((tmp_path / "bench.json").read_text())["judge_cost_model"]["batched_p10_p11_every_call"]["cost_per_100k"] is not None


def test_scale_run_audits_in_chunks_with_bounded_state(tmp_path: Path) -> None:
    """The chunked scale run audits every call, keeps one verdict per call and reports time and memory."""
    from callguard.bench import scale_run
    from tests.helpers import PACK

    r = scale_run(PACK, 450, 3, chunk=200, work_dir=tmp_path)
    assert r["calls"] == 450 and r["verdicts_stored"] == 450 and r["peak_rss_mb"] > 0
    assert r["seconds_for_100k_calls"] > 0 and (tmp_path / "state.db").exists()
