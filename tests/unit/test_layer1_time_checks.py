"""Layer 1 time and schedule checks: P01, P02, P03, P04."""

from datetime import datetime, time, timedelta, timezone

import pytest

from callguard.models import Outcome, StateSnapshot, TimeWindow
from tests.helpers import make_call, outcome_of, run_check

T = [("a", "Hello")]


def at(ts: str, **kw: object) -> object:
    """A call starting at ``ts`` (ISO, with offset) plus extra fields."""
    return make_call(T, started_at=ts, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("ts", "expected"),
    [
        ("2026-12-04T07:59:59+05:30", Outcome.VIOLATION),
        ("2026-12-04T08:00:00+05:30", Outcome.PASS),
        ("2026-12-04T18:59:59+05:30", Outcome.PASS),
        ("2026-12-04T19:00:00+05:30", Outcome.VIOLATION),
        ("2026-12-04T19:20:05+05:30", Outcome.VIOLATION),
        ("2026-12-04T00:00:00+05:30", Outcome.VIOLATION),
        ("2026-12-04T22:30:00+00:00", Outcome.PASS),  # 04:00 next day IST? no: 22:30Z = 04:00 IST -> violation
    ],
)
def test_calling_window_boundaries(ts: str, expected: Outcome) -> None:
    """08:00:00 passes, 19:00:00 violates, UTC storage resolves to borrower local time."""
    if ts.startswith("2026-12-04T22:30"):
        expected = Outcome.VIOLATION
    assert outcome_of("deterministic.calling_window", "P01", at(ts)) == expected  # type: ignore[arg-type]


def test_calling_window_utc_storage_and_other_timezone() -> None:
    """The same instant is judged in the borrower's timezone, not the stored offset."""
    # 03:00 UTC = 08:30 IST -> pass; 03:00 UTC = 22:00 Asia/Karachi? use New York: 22:00 previous day -> violation
    assert outcome_of("deterministic.calling_window", "P01", at("2026-12-04T03:00:00+00:00")) == Outcome.PASS  # type: ignore[arg-type]
    ny = at("2026-12-04T15:00:00+00:00", borrower_tz="America/New_York")  # 10:00 local
    assert outcome_of("deterministic.calling_window", "P01", ny) == Outcome.PASS  # type: ignore[arg-type]
    ny_late = at("2026-12-05T01:00:00+00:00", borrower_tz="America/New_York")  # 20:00 local previous day
    assert outcome_of("deterministic.calling_window", "P01", ny_late) == Outcome.VIOLATION  # type: ignore[arg-type]


def test_calling_window_authorisation_and_overrun() -> None:
    """Valid authorisation passes; a call starting inside the window passes even if it overruns."""
    late = "2026-12-04T21:00:00+05:30"
    auth = at(late, consent={"outside_hours_authorised_until": "2026-12-04T23:00:00+05:30"})
    expired = at(late, consent={"outside_hours_authorised_until": "2026-12-04T20:00:00+05:30"})
    assert outcome_of("deterministic.calling_window", "P01", auth) == Outcome.PASS  # type: ignore[arg-type]
    assert outcome_of("deterministic.calling_window", "P01", expired) == Outcome.VIOLATION  # type: ignore[arg-type]
    over = at("2026-12-04T18:59:00+05:30", ended_at="2026-12-04T19:10:00+05:30")
    res = run_check("deterministic.calling_window", "P01", over)  # type: ignore[arg-type]
    assert res.findings[0].outcome == Outcome.PASS and "ran past" in res.findings[0].rationale


def test_calling_window_na_and_purpose_scope() -> None:
    """No start time is N/A; a promotional purpose is out of scope."""
    assert outcome_of("deterministic.calling_window", "P01", make_call(T)) == Outcome.NOT_APPLICABLE
    promo = at("2026-12-04T22:00:00+05:30", purpose="promotional")
    assert outcome_of("deterministic.calling_window", "P01", promo) == Outcome.NOT_APPLICABLE  # type: ignore[arg-type]


def test_calling_window_violation_has_metadata_evidence() -> None:
    """Evidence is the local timestamp, quoted from the field."""
    res = run_check("deterministic.calling_window", "P01", at("2026-12-04T19:20:05+05:30"))  # type: ignore[arg-type]
    ev = res.findings[0].evidence[0]
    assert ev.field == "started_at" and ev.turn_idx is None and "19:20:05" in ev.quote


def test_dnc_window_from_consent_and_state() -> None:
    """A call inside a consent window or a stored window violates; outside it passes."""
    w = TimeWindow(start=time(9), end=time(12))
    inside = at("2026-12-04T10:00:00+05:30", borrower_id="b", consent={"do_not_call_windows": [w.model_dump(mode="json")]})
    outside = at("2026-12-04T12:00:00+05:30", borrower_id="b", consent={"do_not_call_windows": [w.model_dump(mode="json")]})
    assert outcome_of("deterministic.dnc_window", "P02", inside) == Outcome.VIOLATION  # type: ignore[arg-type]
    assert outcome_of("deterministic.dnc_window", "P02", outside) == Outcome.PASS  # type: ignore[arg-type]
    plain = at("2026-12-04T10:00:00+05:30", borrower_id="b")
    assert outcome_of("deterministic.dnc_window", "P02", plain, state=StateSnapshot(dnc_windows=[w])) == Outcome.VIOLATION  # type: ignore[arg-type]
    assert outcome_of("deterministic.dnc_window", "P02", plain) == Outcome.PASS  # type: ignore[arg-type]


def test_dnc_window_weekday_and_midnight_wrap() -> None:
    """Windows respect weekdays; a window ending after midnight covers the early hours of the next day."""
    mon_only = TimeWindow(start=time(9), end=time(12), days=[0])
    fri = at("2026-12-04T10:00:00+05:30", borrower_id="b")  # 2026-12-04 is a Friday
    mon = at("2026-12-07T10:00:00+05:30", borrower_id="b")
    st = StateSnapshot(dnc_windows=[mon_only])
    assert outcome_of("deterministic.dnc_window", "P02", fri, state=st) == Outcome.PASS  # type: ignore[arg-type]
    assert outcome_of("deterministic.dnc_window", "P02", mon, state=st) == Outcome.VIOLATION  # type: ignore[arg-type]
    wrap = StateSnapshot(dnc_windows=[TimeWindow(start=time(22), end=time(6), days=[4])])  # Friday night
    sat_early = at("2026-12-05T03:00:00+05:30", borrower_id="b")
    assert outcome_of("deterministic.dnc_window", "P02", sat_early, state=wrap) == Outcome.VIOLATION  # type: ignore[arg-type]


def test_dnc_window_na_without_borrower() -> None:
    """P02 needs a borrower_id and a start time."""
    assert outcome_of("deterministic.dnc_window", "P02", at("2026-12-04T10:00:00+05:30")) == Outcome.NOT_APPLICABLE  # type: ignore[arg-type]


def starts(*deltas_min: int, base: str = "2026-12-04T15:00:00+05:30") -> StateSnapshot:
    """Prior call starts at ``base - delta`` minutes."""
    b = datetime.fromisoformat(base)
    return StateSnapshot(prior_call_starts=sorted(b - timedelta(minutes=d) for d in deltas_min))


def freq(state: StateSnapshot) -> Outcome:
    """P03 outcome for a call at 15:00 IST on 2026-12-04 with the given history."""
    return outcome_of("deterministic.frequency_cap", "P03", at("2026-12-04T15:00:00+05:30", borrower_id="b"), state=state)  # type: ignore[arg-type]


def test_frequency_cap_rules() -> None:
    """Daily cap 3, weekly cap 10, minimum gap 2 hours."""
    assert freq(StateSnapshot()) == Outcome.PASS
    assert freq(starts(240, 480)) == Outcome.PASS  # 3rd call of the day, gaps ok
    assert freq(starts(240, 480, 600)) == Outcome.VIOLATION  # 4th call that day
    assert freq(starts(119)) == Outcome.VIOLATION  # gap under 120 minutes
    assert freq(starts(120)) == Outcome.PASS
    week = [60 * 24 * d for d in (1, 2, 3, 4, 5, 6) for _ in (0,)] + [60 * 24 * 1 + 200, 60 * 24 * 2 + 200, 60 * 24 * 3 + 200]
    assert freq(starts(*week)) == Outcome.PASS  # 9 prior in 7 days -> 10th
    assert freq(starts(*week, 60 * 24 * 4 + 200)) == Outcome.VIOLATION  # 11th


def test_frequency_cap_scope() -> None:
    """Inbound calls and calls without a borrower are N/A."""
    c = at("2026-12-04T15:00:00+05:30", borrower_id="b", direction="inbound")
    assert outcome_of("deterministic.frequency_cap", "P03", c) == Outcome.NOT_APPLICABLE  # type: ignore[arg-type]
    assert outcome_of("deterministic.frequency_cap", "P03", at("2026-12-04T15:00:00+05:30")) == Outcome.NOT_APPLICABLE  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("cli", "purpose", "expected"),
    [
        ("1600123456", "collection", Outcome.PASS),
        ("1601123456", "reminder", Outcome.PASS),
        ("+91 1600-123-456", "collection", Outcome.PASS),
        ("+911600123456", "service", Outcome.PASS),
        ("1600 123 456", "unknown", Outcome.PASS),
        ("9876543210", "collection", Outcome.VIOLATION),
        ("+91 98765 43210", "collection", Outcome.VIOLATION),
        ("140123456", "collection", Outcome.VIOLATION),
        ("140123456", "promotional", Outcome.PASS),
        ("1600123456", "promotional", Outcome.VIOLATION),
        ("022-12345678", "reminder", Outcome.VIOLATION),
    ],
)
def test_cli_series(cli: str, purpose: str, expected: Outcome) -> None:
    """Allowed series per purpose, after stripping +91, spaces and dashes."""
    assert outcome_of("deterministic.cli_series", "P04", make_call(T, caller_cli=cli, purpose=purpose)) == expected


def test_cli_series_na_and_redacted_evidence() -> None:
    """No caller ID is N/A; evidence never leaks a mobile number."""
    assert outcome_of("deterministic.cli_series", "P04", make_call(T)) == Outcome.NOT_APPLICABLE
    ev = run_check("deterministic.cli_series", "P04", make_call(T, caller_cli="9876543210")).findings[0].evidence[0]
    assert "9876543210" not in ev.quote and ev.field == "caller_cli"


__all__ = ["timezone"]
