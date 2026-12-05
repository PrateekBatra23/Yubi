"""In-memory state store (tests)."""

from __future__ import annotations

from datetime import UTC, datetime

from callguard.models import CallRecord, DetectedRequests, StateSnapshot, TimeWindow


class MemoryStateStore:
    """Dict-backed implementation of :class:`BorrowerStateStore`."""

    def __init__(self) -> None:
        self._calls: dict[str, dict[str, datetime]] = {}  # borrower -> call_id -> start (UTC)
        self._windows: dict[str, dict[str, list[TimeWindow]]] = {}  # borrower -> call_id -> windows

    def snapshot(self, borrower_id: str, before: datetime, call_id: str | None = None) -> StateSnapshot:
        """History strictly before ``(before, call_id)``."""
        b = before.astimezone(UTC)

        def earlier(s: datetime, cid: str) -> bool:
            return s < b or (call_id is not None and s == b and cid < call_id)

        calls = self._calls.get(borrower_id, {})
        starts = sorted((s, cid) for cid, s in calls.items() if earlier(s, cid))
        wins = [w for cid, ws in self._windows.get(borrower_id, {}).items()
                if cid in calls and earlier(calls[cid], cid) for w in ws]
        return StateSnapshot(prior_call_starts=[s for s, _ in starts], dnc_windows=wins)

    def commit(self, call: CallRecord, detected: DetectedRequests) -> None:
        """Record the call and its detected requests; calls without borrower or start are skipped."""
        if call.borrower_id is None or call.started_at is None:
            return
        self._calls.setdefault(call.borrower_id, {})[call.call_id] = call.started_at.astimezone(UTC)
        self._windows.setdefault(call.borrower_id, {})[call.call_id] = list(detected.dnc_windows)

    def later_calls(self, borrower_id: str, after: datetime, call_id: str) -> list[str]:
        """Committed calls that start after ``(after, call_id)``."""
        a = after.astimezone(UTC)
        calls = self._calls.get(borrower_id, {})
        return sorted(cid for cid, s in calls.items() if s > a or (s == a and cid > call_id))

    def close(self) -> None:
        """Nothing to release."""
