"""The borrower state store protocol."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from callguard.models import CallRecord, DetectedRequests, StateSnapshot


class BorrowerStateStore(Protocol):
    """Per-borrower history: call start times and do-not-call windows.

    A snapshot depends only on the set of committed calls, never on commit order, so frequency and
    do-not-call results do not depend on arrival order. Ties on ``started_at`` break by ``call_id``.
    """

    def snapshot(self, borrower_id: str, before: datetime, call_id: str | None = None) -> StateSnapshot:
        """History strictly before ``(before, call_id)``."""
        ...

    def commit(self, call: CallRecord, detected: DetectedRequests) -> None:
        """Record the call (idempotent per call_id) and the requests detected in it."""
        ...

    def later_calls(self, borrower_id: str, after: datetime, call_id: str) -> list[str]:
        """Call IDs already committed that start after ``(after, call_id)`` (for late-arrival re-runs)."""
        ...

    def close(self) -> None:
        """Release resources."""
        ...


def utc_key(dt: datetime) -> str:
    """Sortable UTC string for a timezone-aware datetime."""

    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
