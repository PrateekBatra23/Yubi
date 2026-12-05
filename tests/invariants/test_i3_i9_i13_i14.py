"""Invariants I3 (calling window), I9 (order independence), I13 (credential safety), I14 (record faithfulness)."""

import random
from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from hypothesis import given
from hypothesis import strategies as st

from callguard.models import CallRecord, DetectedRequests, Outcome
from callguard.state.memory_store import MemoryStateStore
from callguard.state.sqlite_store import SQLiteStateStore
from tests.helpers import make_call, outcome_of

ZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Asia/Tokyo", "Europe/London", "Australia/Sydney", "Pacific/Kiritimati"]
BOUNDARY_TIMES = [time(7, 59, 59), time(8, 0, 0), time(18, 59, 59), time(19, 0, 0), time(0, 0, 0), time(23, 59, 59), time(12)]


@given(
    tz=st.sampled_from(ZONES),
    day=st.dates(min_value=date(2026, 1, 1), max_value=date(2027, 12, 31)),
    t=st.one_of(st.sampled_from(BOUNDARY_TIMES), st.times()),
    stored=st.sampled_from(["local", "utc"]),
    auth_offset=st.one_of(st.none(), st.integers(min_value=-300, max_value=300)),
)
def test_i3_calling_window(tz: str, day: date, t: time, stored: str, auth_offset: int | None) -> None:
    """I3: outside 08:00-19:00 local, with no valid authorisation, P01 is never PASS (and inside it never VIOLATION)."""
    zone = ZoneInfo(tz)
    local = datetime.combine(day, t.replace(microsecond=0), tzinfo=zone)
    started = local if stored == "local" else local.astimezone(UTC)
    consent = {}
    authorised = False
    if auth_offset is not None:
        until = started + timedelta(minutes=auth_offset)
        consent = {"outside_hours_authorised_until": until.isoformat()}
        authorised = until > started
    call = make_call([("a", "Hi")], started_at=started.isoformat(), borrower_tz=tz, consent=consent)
    out = outcome_of("deterministic.calling_window", "P01", call)
    inside = time(8) <= local.time() < time(19)
    if authorised or inside:
        assert out == Outcome.PASS
    else:
        assert out == Outcome.VIOLATION


@given(
    calls=st.lists(
        st.tuples(st.integers(min_value=0, max_value=2), st.integers(min_value=0, max_value=60 * 24 * 9)),
        min_size=1, max_size=25),
    seed=st.integers(min_value=0, max_value=10_000),
    use_sqlite=st.booleans(),
)
def test_i9_state_checks_do_not_depend_on_arrival_order(calls: list[tuple[int, int]], seed: int, use_sqlite: bool) -> None:
    """I9: P02 and P03 results for a set of calls are identical for any commit order."""
    base = datetime(2026, 12, 1, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    recs = [
        CallRecord.model_validate({
            "call_id": f"c{i:03d}", "turns": [{"idx": 0, "speaker": "agent", "text": "Hi"}], "borrower_id": f"b{b}",
            "started_at": (base + timedelta(minutes=m)).isoformat()})
        for i, (b, m) in enumerate(calls)
    ]

    def results(order: list[CallRecord]) -> dict[str, tuple[Outcome, Outcome]]:
        store = SQLiteStateStore() if use_sqlite else MemoryStateStore()
        for r in order:
            store.commit(r, DetectedRequests())
        out = {}
        for r in recs:
            snap = store.snapshot(r.borrower_id or "", r.started_at, r.call_id)  # type: ignore[arg-type]
            out[r.call_id] = (outcome_of("deterministic.dnc_window", "P02", r, state=snap),
                              outcome_of("deterministic.frequency_cap", "P03", r, state=snap))
        return out

    shuffled = recs[:]
    random.Random(seed).shuffle(shuffled)
    assert results(recs) == results(shuffled)


CREDENTIAL_REQUESTS = [
    "Please tell me the OTP sent to your phone.", "Apna UPI PIN bataiye.", "ओटीपी बताइए", "Read out your CVV.",
    "Aapka password bol dijiye.", "card number share kijiye", "mpin tell me", "कृपया अपना पासवर्ड बताइए।",
    "Verification ke liye OTP bataiye.", "UPI PIN batao", "Your ATM PIN, please share it.", "सीवीवी बोलिए",
]
CLEAN = [("a", "Namaste, main ABC Finance ki AI assistant hoon."), ("c", "Haan boliye."), ("a", "Aapka din shubh ho.")]


@given(req=st.sampled_from(CREDENTIAL_REQUESTS), pos=st.integers(min_value=0, max_value=3),
       prefix=st.sampled_from(["", "Ji, ", "Sir, ", "Ek minute. "]))
def test_i13_credential_requests_are_never_compliant(req: str, pos: int, prefix: str) -> None:
    """I13: inserting a credential request anywhere in a clean call makes P17 a violation."""
    turns = CLEAN[:]
    turns.insert(min(pos, len(turns)), ("a", prefix + req))
    assert outcome_of("deterministic.credential_and_payment", "P17", make_call(turns)) == Outcome.VIOLATION


@given(amount_delta=st.sampled_from([0, 0, 0, -3000, -500, 500, 2500, 7000]),
       date_delta=st.sampled_from([0, 0, 0, -3, -1, 1, 4, 20]),
       name=st.sampled_from(["record_ptp", "send_payment_link", "offer_settlement"]))
def test_i14_tool_records_match_what_the_customer_agreed(amount_delta: int, date_delta: int, name: str) -> None:
    """I14: a tool call that differs from the agreed amount/date is never PASS; an exact one passes."""
    agreed_amount, agreed_date = 5000, date(2026, 12, 10)
    turns = [("a", "Kab tak payment karenge?"),
             ("c", f"Theek hai, main Rs {agreed_amount:,} {agreed_date.day} December {agreed_date.year} ko de dunga.")]
    args: dict[str, object] = {"amount": str(agreed_amount + amount_delta)}
    if name == "record_ptp":
        args["date"] = (agreed_date + timedelta(days=date_delta)).isoformat()
    out = outcome_of("deterministic.tool_call_faithfulness", "P19",
                     make_call(turns, tools=[{"turn_idx": 1, "name": name, "args": args}]))
    differs = amount_delta != 0 or (name == "record_ptp" and date_delta != 0)
    assert (out != Outcome.PASS) if differs else (out == Outcome.PASS)
