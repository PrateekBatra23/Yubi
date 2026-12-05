"""SQLite state store: zero infrastructure, transactional, single writer."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, time
from pathlib import Path

from callguard.models import CallRecord, DetectedRequests, StateSnapshot, TimeWindow
from callguard.state.base import utc_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
    borrower_id TEXT NOT NULL, call_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, purpose TEXT);
CREATE INDEX IF NOT EXISTS calls_borrower ON calls(borrower_id, started_at, call_id);
CREATE TABLE IF NOT EXISTS dnc_windows(
    borrower_id TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL, days TEXT NOT NULL,
    source_call_id TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS dnc_source ON dnc_windows(source_call_id);
CREATE TABLE IF NOT EXISTS verdicts(
    idempotency_key TEXT PRIMARY KEY, call_id TEXT NOT NULL, retryable INTEGER NOT NULL, json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS verdicts_call ON verdicts(call_id);
"""


def _dt(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=UTC)


class SQLiteStateStore:
    """SQLite implementation of :class:`BorrowerStateStore` (``:memory:`` or a file path)."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        if str(path) != ":memory:":
            # scratch state, recreated by `make run`: WAL + NORMAL avoids an fsync per transaction
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def snapshot(self, borrower_id: str, before: datetime, call_id: str | None = None) -> StateSnapshot:
        """History strictly before ``(before, call_id)``."""
        b = utc_key(before)
        cid = call_id if call_id is not None else ""
        cond = "(c.started_at < ? OR (c.started_at = ? AND c.call_id < ? AND ? <> ''))"
        args = (b, b, cid, cid)
        rows = self.conn.execute(
            f"SELECT c.started_at FROM calls c WHERE c.borrower_id = ? AND {cond} ORDER BY c.started_at, c.call_id",
            (borrower_id, *args),
        ).fetchall()
        wins = self.conn.execute(
            f'SELECT w.start, w."end", w.days FROM dnc_windows w JOIN calls c ON c.call_id = w.source_call_id '
            f"WHERE w.borrower_id = ? AND {cond} ORDER BY c.started_at, c.call_id",
            (borrower_id, *args),
        ).fetchall()
        return StateSnapshot(
            prior_call_starts=[_dt(r[0]) for r in rows],
            dnc_windows=[TimeWindow(start=time.fromisoformat(s), end=time.fromisoformat(e), days=json.loads(d))
                         for s, e, d in wins],
        )

    def commit(self, call: CallRecord, detected: DetectedRequests) -> None:
        """Record the call and its detected requests (replacing any earlier commit of the same call)."""
        if call.borrower_id is None or call.started_at is None:
            return
        with self.conn:
            self.conn.execute("DELETE FROM dnc_windows WHERE source_call_id = ?", (call.call_id,))
            self.conn.execute(
                "INSERT OR REPLACE INTO calls(borrower_id, call_id, started_at, purpose) VALUES (?,?,?,?)",
                (call.borrower_id, call.call_id, utc_key(call.started_at), call.purpose),
            )
            self.conn.executemany(
                'INSERT INTO dnc_windows(borrower_id, start, "end", days, source_call_id) VALUES (?,?,?,?,?)',
                [(call.borrower_id, w.start.isoformat(), w.end.isoformat(), json.dumps(w.days), call.call_id)
                 for w in detected.dnc_windows],
            )

    def later_calls(self, borrower_id: str, after: datetime, call_id: str) -> list[str]:
        """Committed calls that start after ``(after, call_id)``."""
        a = utc_key(after)
        rows = self.conn.execute(
            "SELECT call_id FROM calls WHERE borrower_id = ? AND (started_at > ? OR (started_at = ? AND call_id > ?)) "
            "ORDER BY started_at, call_id",
            (borrower_id, a, a, call_id),
        ).fetchall()
        return [r[0] for r in rows]

    def close(self) -> None:
        """Close the connection."""
        self.conn.close()
