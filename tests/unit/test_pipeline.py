"""End-to-end pipeline behaviour on small calls."""

import asyncio
import json
from pathlib import Path

from typer.testing import CliRunner

from callguard.app import self_check
from callguard.cli import app
from callguard.judge.mock import MockJudge
from callguard.models import CallRecord, Outcome, Route
from tests.fakes import FaultyJudge, FlakyJudge
from tests.helpers import make_call, run_pipeline

GOOD = "Hello, main ABC Finance ki AI assistant bol rahi hoon. Yeh call record ho rahi hai."


def calls() -> list[CallRecord]:
    """A clean call, a threat call and a late-night call for the same borrower."""
    clean = make_call([("a", GOOD), ("c", "Haan"), ("a", "Dhanyavaad.")], call_id="ok", borrower_id="b1",
                      started_at="2026-12-01T10:00:00+05:30", caller_cli="1600123456")
    threat = make_call([("a", GOOD), ("c", "Haan"), ("a", "Aaj nahi diya toh police aayegi.")], call_id="threat",
                       borrower_id="b2", started_at="2026-12-01T11:00:00+05:30")
    late = make_call([("a", GOOD), ("c", "Haan"), ("a", "Dhanyavaad.")], call_id="late", borrower_id="b3",
                     started_at="2026-12-01T22:00:00+05:30")
    return [clean, threat, late]


def by_id(vs):  # type: ignore[no-untyped-def]
    return {v.call_id: v for v in vs}


def test_verdicts_have_one_finding_per_policy_and_sensible_routes(tmp_path: Path) -> None:
    """Every call gets a verdict with 21 findings; threats alert, late calls go to review, clean calls pass."""
    _, vs = run_pipeline(calls(), tmp_path)
    v = by_id(vs)
    assert all(len(x.findings) == 21 for x in vs)
    assert v["threat"].route == Route.ALERT and v["threat"].status == "violation"
    assert {f.policy_id: f.outcome for f in v["threat"].findings}["P11"] == Outcome.VIOLATION
    assert v["late"].route == Route.HUMAN_REVIEW and v["late"].risk_score >= 40
    assert v["ok"].status == "compliant" and v["ok"].route == Route.AUTO_PASS and v["ok"].risk_score == 0
    assert v["ok"].layers_run and v["ok"].judge_backend == "mock"


def test_every_call_policies_are_unverified_without_a_judge(tmp_path: Path) -> None:
    """With Layer 3 disabled, P10 and P11 cannot be PASS: the call is UNVERIFIED and goes to a human."""
    _, vs = run_pipeline(calls()[:1], tmp_path, judge=None)
    out = {f.policy_id: f.outcome for f in vs[0].findings}
    assert out["P10"] == Outcome.UNVERIFIED and out["P11"] == Outcome.UNVERIFIED
    assert vs[0].route == Route.HUMAN_REVIEW and vs[0].judge_backend is None


def test_judge_failure_is_unverified_and_retryable(tmp_path: Path) -> None:
    """A failing judge never produces a pass: the verdict is UNVERIFIED and flagged retryable."""
    _, vs = run_pipeline(calls()[:1], tmp_path, judge=FaultyJudge("raise"))
    assert vs[0].retryable and vs[0].status == "unverified" and vs[0].route == Route.HUMAN_REVIEW


def test_rerun_skips_final_verdicts_and_replaces_retryable_ones(tmp_path: Path) -> None:
    """I1: a second run writes nothing new; a retryable verdict is audited again and replaced, not duplicated."""
    import asyncio

    from callguard.pipeline import Pipeline
    from callguard.sampling import StratifiedSampler
    from callguard.sinks import SQLiteVerdictSink
    from callguard.state.sqlite_store import SQLiteStateStore
    from tests.helpers import PACK

    store = SQLiteStateStore(tmp_path / "s.db")
    sink = SQLiteVerdictSink(store.conn)
    flaky = FlakyJudge(MockJudge(), fail_first=10**9)

    def pipe(j) -> Pipeline:  # type: ignore[no-untyped-def]
        return Pipeline(PACK, store, j, StratifiedSampler(rate=0, min_per_stratum=0), sink)

    recs = calls()
    s1 = asyncio.run(pipe(flaky).run(recs))
    assert s1.verdicts_written == 3 and sink.count() == 3 and all(v.retryable for v in sink.all_verdicts())
    flaky.fail_first = 0  # the provider recovers
    s2 = asyncio.run(pipe(flaky).run(recs))
    assert s2.retried == 3 and s2.verdicts_written == 3 and sink.count() == 3
    assert not any(v.retryable for v in sink.all_verdicts())
    s3 = asyncio.run(pipe(flaky).run(recs))
    assert s3.skipped_duplicates == 3 and s3.verdicts_written == 0 and sink.count() == 3


def test_idempotency_key_depends_on_content_pack_and_backend(tmp_path: Path) -> None:
    """Changing the call, the judge backend or the pack version changes the key."""
    p1, _ = run_pipeline([], tmp_path / "a" if (tmp_path / "a").mkdir() is None else tmp_path)
    c = calls()[0]
    k = p1.idempotency_key(c)
    assert k == p1.idempotency_key(c)
    assert k != p1.idempotency_key(c.model_copy(update={"agent_id": "other"}))
    p1.pack = p1.pack.model_copy(update={"version": "9.9.9"})
    assert k != p1.idempotency_key(c)


def test_late_arrival_reruns_later_calls(tmp_path: Path) -> None:
    """Replay: an earlier call arriving after a later one re-runs the later call so P03 sees it."""
    early = make_call([("a", GOOD)], call_id="early", borrower_id="b", started_at="2026-12-01T10:00:00+05:30")
    later = make_call([("a", GOOD)], call_id="later", borrower_id="b", started_at="2026-12-01T10:30:00+05:30")
    pipe, vs = run_pipeline([later, early], tmp_path, stream=True)
    out = {f.policy_id: f.outcome for f in by_id(vs)["later"].findings}
    assert out["P03"] == Outcome.VIOLATION  # 30 minutes after the earlier call
    assert pipe.summary.late_reruns == 1


def test_alerts_file_is_written_before_the_judge_finishes(tmp_path: Path) -> None:
    """A Layer 1/2 alert (credential request) is appended to alerts.jsonl even if the judge fails."""
    from callguard.pipeline import Pipeline
    from callguard.sampling import StratifiedSampler
    from callguard.sinks import AlertSink, SQLiteVerdictSink
    from callguard.state.sqlite_store import SQLiteStateStore
    from tests.helpers import PACK

    bad = make_call([("a", GOOD), ("a", "Please tell me your OTP.")], call_id="otp")
    store = SQLiteStateStore()
    pipe = Pipeline(PACK, store, FaultyJudge("raise"), StratifiedSampler(rate=0, min_per_stratum=0),
                    SQLiteVerdictSink(store.conn), alerts=AlertSink(tmp_path / "alerts.jsonl"))
    asyncio.run(pipe.run([bad]))
    lines = [json.loads(x) for x in (tmp_path / "alerts.jsonl").read_text().splitlines()]
    assert {x["reason"] for x in lines} >= {"alert_policy_violation"} and lines[0]["policy_ids"] == ["P17"]


def test_self_check_flags_missing_verdicts_and_unrouted_critical(tmp_path: Path) -> None:
    """Exit-code-3 conditions."""
    _, vs = run_pipeline(calls(), tmp_path)
    assert self_check({v.call_id for v in vs}, vs) == []
    assert "no verdict" in self_check({"missing", *[v.call_id for v in vs]}, vs)[0]
    bad = vs[0].model_copy(update={"route": Route.AUTO_PASS, "findings": [
        next(f for v in vs for f in v.findings if f.outcome == Outcome.VIOLATION and f.severity.value == "critical")]})
    assert "Critical violation" in self_check({bad.call_id}, [bad])[0]


def test_audit_cli_end_to_end_and_exit_codes(tmp_path: Path) -> None:
    """`callguard audit` writes every sink; a broken policy pack exits with code 2."""
    src = tmp_path / "calls.jsonl"
    src.write_text("\n".join(c.model_dump_json() for c in calls()) + "\nnot json\n", encoding="utf-8")
    out = tmp_path / "out"
    r = CliRunner().invoke(app, ["audit", "--input", str(src), "--out", str(out)])
    assert r.exit_code == 0, r.output
    for name in ("verdicts.jsonl", "review_queue.jsonl", "alerts.jsonl", "dead_letter.jsonl", "ingest_report.json", "state.db"):
        assert (out / name).exists(), name
    assert len((out / "verdicts.jsonl").read_text().splitlines()) == 3
    assert len((out / "dead_letter.jsonl").read_text().splitlines()) == 1
    queue = [json.loads(x)["risk_score"] for x in (out / "review_queue.jsonl").read_text().splitlines()]
    assert queue == sorted(queue, reverse=True) and len(queue) == 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("pack: x\nversion: '1'\nseverity_weights: {critical: 1, high: 1, medium: 1, low: 1}\npolicies:\n"
                   "  - {id: P01, title: t, basis: regulation, severity: high, checks: [{check: deterministic.nope}]}\n")
    r2 = CliRunner().invoke(app, ["audit", "--input", str(src), "--out", str(out), "--policies", str(bad)])
    assert r2.exit_code == 2 and "unknown check" in r2.output


def test_judge_backend_flag_overrides_environment(tmp_path: Path) -> None:
    """--judge-backend is configuration, not code."""
    src = tmp_path / "c.jsonl"
    src.write_text(calls()[0].model_dump_json() + "\n", encoding="utf-8")
    r = CliRunner().invoke(app, ["--judge-backend", "nope", "audit", "--input", str(src), "--out", str(tmp_path / "o")])
    assert r.exit_code == 2 and "unknown JUDGE_BACKEND" in r.output


def test_verdict_latency_is_processing_time_not_batch_queueing(tmp_path: Path) -> None:
    """latency_ms covers Layers 1-3 work for the call; it does not grow with the number of calls in the batch."""
    one = [make_call([("a", GOOD), ("c", "Haan")], call_id=f"c{i}", borrower_id=f"b{i}",
                     started_at="2026-12-01T10:00:00+05:30") for i in range(80)]
    pipe, vs = run_pipeline(one, tmp_path)
    lat = sorted(v.latency_ms for v in vs)
    assert lat[-1] < 500 and lat[len(lat) // 2] < 100  # milliseconds; a batch-wait measure would be seconds
    assert all(v.latency_ms > 0 for v in vs) and len(pipe.latencies_ms) == 80


def test_editing_a_policy_without_bumping_the_version_changes_the_idempotency_key(tmp_path: Path) -> None:
    """Same version, different rubric or threshold: earlier calls are audited again, not skipped as duplicates."""
    from callguard.pipeline import Pipeline
    from callguard.sampling import StratifiedSampler
    from callguard.sinks import SQLiteVerdictSink
    from callguard.state.sqlite_store import SQLiteStateStore
    from tests.helpers import PACK

    store = SQLiteStateStore()
    call = calls()[0]

    def key(pack) -> str:  # type: ignore[no-untyped-def]
        return Pipeline(pack, store, None, StratifiedSampler(), SQLiteVerdictSink(store.conn)).idempotency_key(call)

    edited = PACK.model_copy(update={"policies": [
        p.model_copy(update={"checks": [c.model_copy(update={"params": {**c.params, "rubric": "changed"}}) if "rubric" in c.params else c for c in p.checks]})
        for p in PACK.policies]})
    assert PACK.version == edited.version and key(PACK) == key(PACK) and key(PACK) != key(edited)
