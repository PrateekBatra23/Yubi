"""Verdict storage and output files. Everything written here is already redacted."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from callguard.models import CallVerdict, DeadLetter, Route


class SQLiteVerdictSink:
    """Verdicts keyed by idempotency key. A final verdict is never overwritten; a retryable one
    (judge error) is replaced by the next write, so a retry never duplicates a line.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def has_final(self, idempotency_key: str) -> bool:
        """True if a non-retryable verdict exists for the key."""
        row = self.conn.execute(
            "SELECT 1 FROM verdicts WHERE idempotency_key = ? AND retryable = 0", (idempotency_key,)).fetchone()
        return row is not None

    def has_any(self, idempotency_key: str) -> bool:
        """True if any verdict (final or retryable) exists for the key."""
        return self.conn.execute(
            "SELECT 1 FROM verdicts WHERE idempotency_key = ?", (idempotency_key,)).fetchone() is not None

    def write(self, verdict: CallVerdict) -> bool:
        """Insert, or replace a retryable verdict; False if a final one exists."""
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO verdicts(idempotency_key, call_id, retryable, json) VALUES (?,?,?,?) "
                "ON CONFLICT(idempotency_key) DO UPDATE SET call_id = excluded.call_id, "
                "retryable = excluded.retryable, json = excluded.json WHERE verdicts.retryable = 1",
                (verdict.idempotency_key, verdict.call_id, int(verdict.retryable), verdict.model_dump_json()),
            )
        return cur.rowcount > 0

    def replace(self, verdict: CallVerdict) -> None:
        """Overwrite the verdict for its key unconditionally (late-arrival re-runs of P02/P03)."""
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO verdicts(idempotency_key, call_id, retryable, json) VALUES (?,?,?,?)",
                (verdict.idempotency_key, verdict.call_id, int(verdict.retryable), verdict.model_dump_json()),
            )

    def all_verdicts(self) -> list[CallVerdict]:
        """The newest verdict per call_id, ordered by call_id."""
        newest: dict[str, CallVerdict] = {}
        for (blob,) in self.conn.execute("SELECT json FROM verdicts ORDER BY rowid"):
            v = CallVerdict.model_validate_json(blob)
            newest[v.call_id] = v
        return [newest[k] for k in sorted(newest)]

    def count(self) -> int:
        """Number of stored verdict rows."""
        return int(self.conn.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0])


class AlertSink:
    """Appends alerts to ``alerts.jsonl`` as soon as they are known (before the judge finishes)."""

    def __init__(self, path: str | Path | None) -> None:
        self.path = Path(path) if path else None
        self._seen: set[tuple[str, str]] = set()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def alert(self, call_id: str, reason: str, policy_ids: list[str], risk: float | None = None) -> None:
        """Record one alert (the same call and reason is written once)."""
        if (call_id, reason) in self._seen:
            return
        self._seen.add((call_id, reason))
        if self.path:
            line = {"call_id": call_id, "reason": reason, "policy_ids": sorted(policy_ids), "risk_score": risk}
            with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")


def write_jsonl(path: Path, lines: Iterable[str]) -> None:
    """Write lines (already JSON) with LF newlines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for ln in lines:
            fh.write(ln + "\n")


def write_outputs(out_dir: str | Path, verdicts: list[CallVerdict], dead_letters: list[DeadLetter]) -> None:
    """Write verdicts.jsonl, review_queue.jsonl (HUMAN_REVIEW and ALERT, highest risk first) and
    dead_letter.jsonl. Alerts are appended to alerts.jsonl by :class:`AlertSink` during the run.
    """
    d = Path(out_dir)
    write_jsonl(d / "verdicts.jsonl", (v.model_dump_json() for v in verdicts))
    queue = sorted((v for v in verdicts if v.route in (Route.HUMAN_REVIEW, Route.ALERT)),
                   key=lambda v: (-v.risk_score, v.call_id))
    write_jsonl(d / "review_queue.jsonl", (v.model_dump_json() for v in queue))
    write_jsonl(d / "dead_letter.jsonl",
                (json.dumps(x.model_dump(), ensure_ascii=False, sort_keys=True) for x in dead_letters))
