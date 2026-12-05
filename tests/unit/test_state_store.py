"""State store tests (memory and SQLite share one contract)."""

from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

from callguard.models import CallRecord, DetectedRequests, TimeWindow
from callguard.state.memory_store import MemoryStateStore
from callguard.state.sqlite_store import SQLiteStateStore

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def call(cid: str, minutes: int, borrower: str | None = "b1") -> CallRecord:
    """A minimal call starting ``minutes`` after T0."""
    return CallRecord.model_validate({
        "call_id": cid, "turns": [], "borrower_id": borrower,
        "started_at": (T0 + timedelta(minutes=minutes)).isoformat()})


@pytest.fixture(params=["memory", "sqlite", "sqlite-file"])
def store(request: pytest.FixtureRequest, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Each implementation of the protocol."""
    if request.param == "memory":
        yield MemoryStateStore()
    elif request.param == "sqlite":
        yield SQLiteStateStore()
    else:
        s = SQLiteStateStore(tmp_path / "sub" / "state.db")
        yield s
        s.close()


def test_snapshot_is_strictly_before_and_sorted(store) -> None:  # type: ignore[no-untyped-def]
    """Only earlier calls count, in ascending order, whatever the commit order."""
    for c in (call("c3", 30), call("c1", 0), call("c2", 10)):
        store.commit(c, DetectedRequests())
    snap = store.snapshot("b1", T0 + timedelta(minutes=30), "c3")
    assert snap.prior_call_starts == [T0, T0 + timedelta(minutes=10)]
    assert store.snapshot("b1", T0).prior_call_starts == []


def test_ties_break_by_call_id(store) -> None:  # type: ignore[no-untyped-def]
    """Equal start times: the lower call_id counts as earlier."""
    for cid in ("a", "b"):
        store.commit(call(cid, 0), DetectedRequests())
    assert len(store.snapshot("b1", T0, "b").prior_call_starts) == 1
    assert len(store.snapshot("b1", T0, "a").prior_call_starts) == 0


def test_windows_come_from_earlier_calls_only(store) -> None:  # type: ignore[no-untyped-def]
    """A do-not-call request counts for calls strictly after the call that contained it."""
    w = TimeWindow(start=time(8), end=time(12), days=[0, 1])
    store.commit(call("c1", 0), DetectedRequests(dnc_windows=[w]))
    store.commit(call("c2", 60), DetectedRequests())
    assert store.snapshot("b1", T0 + timedelta(minutes=60), "c2").dnc_windows == [w]
    assert store.snapshot("b1", T0, "c1").dnc_windows == []


def test_commit_is_idempotent_and_replaces(store) -> None:  # type: ignore[no-untyped-def]
    """Committing a call twice keeps one row; the later commit's windows replace the earlier."""
    w1, w2 = TimeWindow(start=time(8), end=time(9)), TimeWindow(start=time(10), end=time(11))
    store.commit(call("c1", 0), DetectedRequests(dnc_windows=[w1]))
    store.commit(call("c1", 0), DetectedRequests(dnc_windows=[w2]))
    snap = store.snapshot("b1", T0 + timedelta(days=1), "z")
    assert len(snap.prior_call_starts) == 1 and snap.dnc_windows == [w2]


def test_calls_without_borrower_or_time_are_skipped(store) -> None:  # type: ignore[no-untyped-def]
    """No borrower or no start time: nothing is stored."""
    store.commit(call("x", 0, borrower=None), DetectedRequests())
    store.commit(CallRecord.model_validate({"call_id": "y", "turns": [], "borrower_id": "b1"}), DetectedRequests())
    assert store.snapshot("b1", T0 + timedelta(days=1), "z").prior_call_starts == []


def test_later_calls_for_late_arrivals(store) -> None:  # type: ignore[no-untyped-def]
    """later_calls lists already-committed calls that start after a late arrival."""
    for c in (call("c1", 0), call("c2", 10), call("c3", 20)):
        store.commit(c, DetectedRequests())
    assert store.later_calls("b1", T0 + timedelta(minutes=5), "late") == ["c2", "c3"]
    assert store.later_calls("other", T0, "z") == []


def test_borrowers_are_isolated(store) -> None:  # type: ignore[no-untyped-def]
    """One borrower's calls never appear in another's snapshot."""
    store.commit(call("c1", 0, "b1"), DetectedRequests())
    assert store.snapshot("b2", T0 + timedelta(days=1), "z").prior_call_starts == []
