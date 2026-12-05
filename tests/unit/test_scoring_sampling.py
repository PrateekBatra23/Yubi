"""Risk score, routing, sampling and Wilson intervals."""

import pytest

from callguard.models import CallRecord, Evidence, Finding, Layer, Outcome, Route
from callguard.sampling import (
    StratifiedSampler,
    dpd_bucket,
    estimate_violation_rate,
    hash_fraction,
    required_sample_size,
    select_calls,
    stratum_of,
)
from callguard.scoring import call_status, risk_score, route_call
from tests.helpers import PACK

W = PACK.severity_weights
POL = {p.id: p for p in PACK.policies}


def f(pid: str, outcome: Outcome, conf: float = 1.0) -> Finding:
    """A finding for ``pid`` with severity from the pack."""
    ev = [Evidence(turn_idx=0, quote="q")] if outcome == Outcome.VIOLATION else []
    return Finding(policy_id=pid, check_id="x", layer=Layer.DETECTOR, outcome=outcome, severity=POL[pid].severity,
                   confidence=conf, evidence=ev, rationale="r")


def test_risk_formula() -> None:
    """Weighted confidence for violations, half weight for unverified, capped at 100."""
    assert risk_score([f("P01", Outcome.VIOLATION)], W) == 40
    assert risk_score([f("P01", Outcome.VIOLATION, 0.5)], W) == 20
    assert risk_score([f("P03", Outcome.UNVERIFIED)], W) == 10  # high weight 20 * 0.5
    assert risk_score([f("P04", Outcome.PASS), f("P08", Outcome.NOT_APPLICABLE)], W) == 0
    assert risk_score([f(p, Outcome.VIOLATION) for p in ("P01", "P07", "P08", "P09")], W) == 100


def test_status() -> None:
    """violation > unverified > compliant."""
    assert call_status([f("P01", Outcome.PASS)]) == "compliant"
    assert call_status([f("P01", Outcome.PASS), f("P02", Outcome.UNVERIFIED)]) == "unverified"
    assert call_status([f("P02", Outcome.UNVERIFIED), f("P01", Outcome.VIOLATION)]) == "violation"


@pytest.mark.parametrize(
    ("findings", "wellbeing", "qa", "expected"),
    [
        ([f("P10", Outcome.VIOLATION)], False, False, Route.ALERT),  # alert policy
        ([f("P01", Outcome.VIOLATION)], False, False, Route.HUMAN_REVIEW),  # critical, not alert
        ([f("P03", Outcome.VIOLATION)], False, False, Route.HUMAN_REVIEW),  # high
        ([f("P04", Outcome.VIOLATION)], False, False, Route.SAMPLE),  # medium only
        ([f("P04", Outcome.VIOLATION), f("P01", Outcome.UNVERIFIED)], False, False, Route.HUMAN_REVIEW),
        ([f("P01", Outcome.UNVERIFIED)], False, False, Route.HUMAN_REVIEW),
        ([f("P01", Outcome.PASS)], True, False, Route.ALERT),  # wellbeing
        ([f("P01", Outcome.PASS)], False, True, Route.SAMPLE),  # QA sample
        ([f("P01", Outcome.PASS)], False, False, Route.AUTO_PASS),
        ([f("P17", Outcome.VIOLATION), f("P01", Outcome.VIOLATION)], False, False, Route.ALERT),
    ],
)
def test_routing_first_match_wins(findings: list[Finding], wellbeing: bool, qa: bool, expected: Route) -> None:
    """The routing table."""
    assert route_call(findings, POL, wellbeing, qa) == expected


def call(cid: str, dpd: int | None = 10, agent: str = "a1") -> CallRecord:
    """A minimal call in a chosen stratum."""
    return CallRecord.model_validate({"call_id": cid, "turns": [], "agent_id": agent, "loan": {"dpd": dpd}})


def test_dpd_buckets_and_strata() -> None:
    """Bucket edges and the stratum tuple."""
    assert [dpd_bucket(x) for x in (0, 30, 31, 60, 61, 90, 91, None)] == ["0-30", "0-30", "31-60", "31-60", "61-90", "61-90", "over-90", "unknown"]
    assert stratum_of(call("x", 45, "bot")) == ("bot", "unknown", "mixed", "unknown", "31-60")


def test_hash_fraction_is_stable_and_salted() -> None:
    """h in [0,1), same input same output, salts independent."""
    assert hash_fraction("judge", "c1") == hash_fraction("judge", "c1")
    assert hash_fraction("judge", "c1") != hash_fraction("qa", "c1")
    assert all(0 <= hash_fraction("judge", f"c{i}") < 1 for i in range(200))


def test_selection_depends_on_the_set_not_the_order_and_respects_the_minimum() -> None:
    """Order independence, ~rate sampling, and min_per_stratum top-up for small strata."""
    calls = [call(f"c{i:04d}") for i in range(2000)] + [call(f"s{i}", dpd=200) for i in range(5)]
    a = select_calls(calls, "judge", 0.05, 3)
    b = select_calls(list(reversed(calls)), "judge", 0.05, 3)
    assert a == b
    big = {c for c in a if c.startswith("c")}
    assert 60 < len(big) < 140
    assert len({c for c in a if c.startswith("s")}) >= 3  # small stratum topped up
    assert select_calls(calls[:2], "judge", 0.0, 3) == {"c0000", "c0001"}  # fewer eligible than the minimum: all
    assert select_calls(calls, "judge", 0.0, 0) == set()


def test_sampler_selects_independently_for_judge_and_qa() -> None:
    """The two selections use different salts."""
    calls = [call(f"c{i:04d}") for i in range(1000)]
    s = StratifiedSampler(rate=0.1, min_per_stratum=0)
    s.prepare(calls)
    j = {c.call_id for c in calls if s.select_for_judge(c)}
    q = {c.call_id for c in calls if s.select_for_qa(c)}
    assert j != q and 50 < len(j) < 160 and 50 < len(q) < 160
    streaming = StratifiedSampler(rate=0.1, streaming=True)
    assert {c.call_id for c in calls if streaming.select_for_judge(c)} == {c.call_id for c in calls if hash_fraction("judge", c.call_id) < 0.1}


def test_wilson_interval_known_values() -> None:
    """Wilson 95% interval against known values."""
    p, lo, hi = estimate_violation_rate(0, 10)
    assert (p, lo) == (0.0, 0.0) and hi == pytest.approx(0.2775, abs=1e-3)
    p, lo, hi = estimate_violation_rate(10, 100)
    assert (lo, hi) == (pytest.approx(0.0552, abs=1e-3), pytest.approx(0.1744, abs=1e-3))
    p, lo, hi = estimate_violation_rate(50, 100)
    assert (lo, hi) == (pytest.approx(0.4038, abs=1e-3), pytest.approx(0.5962, abs=1e-3))
    assert estimate_violation_rate(0, 0) == (0.0, 0.0, 1.0)


def test_required_sample_size() -> None:
    """About 385 calls for +/-5% at p = 0.5."""
    assert required_sample_size(0.05) == 385 and required_sample_size(0.1) == 97
