"""Invariants I4 (evidence integrity), I6 (determinism), I7 (critical routing), I8 (monotonic risk),
I9 (order independence, batch and replay) and I10 (no silent drop). I1 and I2 also have unit forms elsewhere."""

import json
import os
import subprocess
import sys
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from callguard.ingest.loader import load_records
from callguard.models import Evidence, Finding, Layer, Outcome, Route, Severity
from callguard.redact import redact_call
from callguard.scoring import risk_score
from callguard.synth.generator import generate
from tests.helpers import PACK, ROOT, comparable, run_pipeline

SLOW = settings(max_examples=int(os.environ.get("SLOW_EXAMPLES", "6")), deadline=None, suppress_health_check=list(HealthCheck))


@SLOW
@given(seed=st.integers(0, 10_000), bank=st.sampled_from(["A", "B"]))
def test_i4_i7_evidence_is_quoted_from_redacted_turns_and_critical_violations_reach_a_human(
    seed: int, bank: str, tmp_path_factory) -> None:  # type: ignore[no-untyped-def]
    """I4: every violation has evidence and each quote is a substring of the redacted turn.
    I7: every call with a Critical violation is routed HUMAN_REVIEW or ALERT."""
    recs, _ = generate(60, seed, bank)  # type: ignore[arg-type]
    _, vs = run_pipeline(recs, tmp_path_factory.mktemp("p"))
    red = {r.call_id: redact_call(r, PACK.lender) for r in recs}
    assert len(vs) == len(recs)
    for v in vs:
        for f in v.findings:
            if f.outcome == Outcome.VIOLATION:
                assert f.evidence
            for e in f.evidence:
                if e.turn_idx is not None:
                    assert e.quote in red[v.call_id][e.turn_idx], (v.call_id, f.policy_id, e.quote)
        if any(f.outcome == Outcome.VIOLATION and f.severity == Severity.CRITICAL for f in v.findings):
            assert v.route in (Route.HUMAN_REVIEW, Route.ALERT)


def finding(outcome: Outcome, sev: Severity, conf: float) -> Finding:
    """A finding for risk tests."""
    ev = [Evidence(turn_idx=0, quote="q")] if outcome == Outcome.VIOLATION else []
    return Finding(policy_id="P01", check_id="x", layer=Layer.DETECTOR, outcome=outcome, severity=sev, confidence=conf,
                   evidence=ev, rationale="r")


finding_st = st.builds(finding, st.sampled_from(list(Outcome)), st.sampled_from(list(Severity)), st.floats(0, 1))


@given(base=st.lists(finding_st, max_size=8), extra_sev=st.sampled_from(list(Severity)), conf=st.floats(0, 1))
def test_i8_adding_a_violation_never_lowers_the_risk(base: list[Finding], extra_sev: Severity, conf: float) -> None:
    """I8: monotonic risk."""
    w = PACK.severity_weights
    assert risk_score([*base, finding(Outcome.VIOLATION, extra_sev, conf)], w) >= risk_score(base, w)
    assert 0 <= risk_score(base, w) <= 100


def test_i6_determinism_across_runs_and_hash_seeds(tmp_path: Path) -> None:
    """I6: Layers 1-2 and the mock judge give identical verdicts across runs and PYTHONHASHSEED values."""
    lines = (ROOT / "data" / "sample" / "calls.jsonl").read_text(encoding="utf-8").splitlines()[:50]
    src = tmp_path / "calls.jsonl"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    results = []
    for i, hs in enumerate(("0", "4242", "random")):
        out = tmp_path / f"out{i}"
        env = {**os.environ, "PYTHONHASHSEED": hs, "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, "-m", "callguard", "audit", "--input", str(src), "--out", str(out)],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        assert r.returncode == 0, r.stderr
        rows = [json.loads(x) for x in (out / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()]
        for row in rows:
            row.pop("processed_at"), row.pop("latency_ms")
        results.append(rows)
    assert results[0] == results[1] == results[2] and len(results[0]) == 50


@SLOW
@given(seed=st.integers(0, 1000), shuffle=st.integers(0, 10_000))
def test_i9_order_independence_in_batch_and_replay_modes(seed: int, shuffle: int, tmp_path_factory) -> None:  # type: ignore[no-untyped-def]
    """I9: shuffling the input gives the same verdicts, P02 and P03 included, in batch and in replay mode."""
    recs, _ = generate(45, seed, "A")
    ref = {v.call_id: comparable(v) for v in run_pipeline(recs, tmp_path_factory.mktemp("ref"))[1]}
    batch = {v.call_id: comparable(v) for v in run_pipeline(recs, tmp_path_factory.mktemp("b"), shuffle_seed=shuffle)[1]}
    replay = {v.call_id: comparable(v) for v in run_pipeline(
        recs, tmp_path_factory.mktemp("r"), stream=True, shuffle_seed=shuffle)[1]}
    assert batch == ref
    assert replay == ref


@given(lines=st.lists(st.sampled_from([
    "{not json", "[1, 2]", '"text"', "42", '{"call_id": "x"}', '{"call_id": "y", "turns": "no"}',
    '{"call_id": "z", "turns": [{"idx": 5, "speaker": "agent", "text": "gap"}]}', "",
    '{"call_id": "ok1", "turns": []}', '{"call_id": "ok2", "turns": [{"idx": 0, "speaker": "agent", "text": "hi"}]}',
]), max_size=14))
def test_i10_nothing_is_dropped_silently(lines: list[str], tmp_path_factory) -> None:  # type: ignore[no-untyped-def]
    """I10: valid + dead-lettered == non-empty input lines, and every dead letter names its error."""
    p = tmp_path_factory.mktemp("i10") / "in.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = load_records(p)
    assert len(res.records) + len(res.dead_letters) == res.input_lines == sum(1 for x in lines if x.strip())
    assert all(d.errors and d.source_file and d.line_no >= 1 for d in res.dead_letters)
