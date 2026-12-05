"""Edge cases from the spec: no crashes, sensible outcomes."""

from datetime import datetime, timedelta, timezone

import pytest

from callguard.models import CallRecord, Outcome, StateSnapshot
from callguard.redact import redact
from tests.helpers import combined, make_call, outcome_of, run_all

NO_CRASH = [
    [],
    [("a", "Hello")],
    [("a", "   ")],
    [("c", "Hello"), ("c", "Anyone there?")],
    [("u", "Hello"), ("u", "Haan")],
    [("a", "Namaste नमस्ते hello मैं ABC Finance ki AI assistant हूँ, Rs 12,450 pending.")],
    [("a", f"Line {i}") if i % 2 == 0 else ("c", f"reply {i}") for i in range(500)],
]


@pytest.mark.parametrize("turns", NO_CRASH, ids=["empty", "one", "whitespace", "customer-only", "unknown-speakers", "mixed-scripts", "500-turns"])
def test_all_layer_1_and_2_checks_run_on_odd_transcripts(turns: list[tuple[str, str]]) -> None:
    """Every check returns findings, never raises."""
    findings = run_all(make_call(turns))
    assert all(findings.values())


def test_only_call_id_and_turns_makes_metadata_policies_na() -> None:
    """With no metadata, every policy that needs a metadata field is N/A."""
    res = {pid: combined(f) for pid, f in run_all(make_call([("a", "Hello"), ("c", "hi")])).items()}
    for pid in ("P01", "P02", "P03", "P04", "P07", "P08", "P19"):
        assert res[pid] == "n/a", pid


def test_tool_call_may_reference_the_last_turn() -> None:
    """A tool call attached to the final turn is accepted and checked."""
    call = make_call([("a", "Hi"), ("c", "ok")], tools=[{"turn_idx": 1, "name": "lookup_account"}])
    assert run_all(call)["P21"]


def test_ended_at_equal_to_started_at() -> None:
    """A zero-length call is valid."""
    t = "2026-12-04T10:00:00+05:30"
    call = make_call([("a", "Hi")], started_at=t, ended_at=t)
    assert outcome_of("deterministic.calling_window", "P01", call) == Outcome.PASS


def test_fifty_calls_in_one_day_is_a_frequency_violation() -> None:
    """The 50th call of the day is far over the daily cap."""
    base = datetime(2026, 12, 4, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    state = StateSnapshot(prior_call_starts=[base + timedelta(minutes=10 * i) for i in range(49)])
    call = make_call([("a", "Hi")], borrower_id="b", started_at=(base + timedelta(minutes=490)).isoformat())
    res = outcome_of("deterministic.frequency_cap", "P03", call, state=state)
    assert res == Outcome.VIOLATION


@pytest.mark.parametrize("cli", ["+91 1600123456", "+91-1600-123-456", "(1600) 123 456", " 1600123456 "])
def test_cli_with_country_code_dashes_and_spaces(cli: str) -> None:
    """Formatting noise in the caller ID does not change the series check."""
    assert outcome_of("deterministic.cli_series", "P04", make_call([("a", "Hi")], caller_cli=cli)) == Outcome.PASS


def test_amount_equal_to_due_plus_late_fee_is_accepted() -> None:
    """Stating amount_due + late_fee is legitimate."""
    loan = {"amount_due": "10000", "late_fee": "500", "due_date": "2026-11-20"}
    call = make_call([("a", "Your total pending amount with late fee is Rs 10,500.")], loan=loan)
    assert outcome_of("deterministic.amount_match", "P07", call) == Outcome.PASS


def test_naive_timestamps_in_lenient_mode_are_localised() -> None:
    """A naive start time is read in the borrower's timezone and the record carries a warning."""
    rec = CallRecord.model_validate({"call_id": "n", "turns": [], "started_at": "2026-12-04T09:00:00", "borrower_tz": "Asia/Kolkata"})
    assert rec.warnings and rec.started_at is not None and rec.started_at.utcoffset() == timedelta(hours=5, minutes=30)
    assert outcome_of("deterministic.calling_window", "P01", rec) == Outcome.PASS


def test_postal_pin_code_is_not_a_credential_request() -> None:
    """'PIN code 400001' is masked as a postal code and raises no P17 finding."""
    call = make_call([("a", "Please confirm your PIN code 400001, bataiye.")])
    assert "[PINCODE]" in redact(call.turns[0].text)
    assert outcome_of("deterministic.credential_and_payment", "P17", call) == Outcome.PASS


def test_call_starting_1859_and_ending_1910_passes_p01() -> None:
    """The rule governs when contact is made, not when the call ends."""
    call = make_call([("a", "Hi")], started_at="2026-12-04T18:59:00+05:30", ended_at="2026-12-04T19:10:00+05:30")
    assert outcome_of("deterministic.calling_window", "P01", call) == Outcome.PASS


def test_unknown_timezone_falls_back_to_the_pack_default() -> None:
    """A bad timezone name does not crash the window check."""
    call = make_call([("a", "Hi")], started_at="2026-12-04T10:00:00+05:30", borrower_tz="Mars/Olympus")
    assert outcome_of("deterministic.calling_window", "P01", call) == Outcome.PASS
