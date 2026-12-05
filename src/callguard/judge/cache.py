"""Response cache for Layer 3 judge calls (``out/judge_cache.db``); only redacted text is stored."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from callguard.judge.base import JudgeBackend, JudgeBatchRequest, JudgeBatchResponse

SCHEMA = """
CREATE TABLE IF NOT EXISTS judge_cache(
    key TEXT PRIMARY KEY, response_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
"""


def cache_key(backend_name: str, model: str, prompt_version: str, req: JudgeBatchRequest) -> str:
    """sha256 of backend + model + prompt_version + sorted policy ids + the redacted transcript."""
    policy_ids = ",".join(sorted(q.policy_id for q in req.queries))
    # rubrics and examples are part of the prompt: editing a policy must not serve a stale answer
    rubrics = hashlib.sha256("".join(
        "|".join([q.policy_id, q.rubric, *q.examples_violation, *q.examples_pass])
        for q in sorted(req.queries, key=lambda q: q.policy_id)).encode("utf-8")).hexdigest()
    transcript = "\n".join(f"{idx}|{speaker}|{text}" for idx, speaker, text in req.transcript)
    raw = "\x1f".join([backend_name, model, prompt_version, policy_ids, rubrics, transcript])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class JudgeCache:
    """SQLite-backed cache keyed by :func:`cache_key` (``:memory:`` or a file path)."""

    def __init__(self, path: str | Path = "out/judge_cache.db") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def get(self, key: str) -> JudgeBatchResponse | None:
        """Return the cached response for ``key``, or None on a miss."""
        row = self.conn.execute("SELECT response_json FROM judge_cache WHERE key = ?", (key,)).fetchone()
        return JudgeBatchResponse.model_validate_json(row[0]) if row else None

    def set(self, key: str, response: JudgeBatchResponse) -> None:
        """Store ``response`` under ``key``, replacing any earlier entry."""
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO judge_cache(key, response_json) VALUES (?, ?)", (key, response.model_dump_json())
            )

    def close(self) -> None:
        """Close the connection."""
        self.conn.close()


class CachedJudgeBackend:
    """Wraps a :class:`JudgeBackend` with :class:`JudgeCache`; a hit skips the inner call entirely.

    The mock backend bypasses the cache -- callers simply never wrap it.
    """

    def __init__(self, inner: JudgeBackend, cache: JudgeCache, prompt_version: str | None = None) -> None:
        self._inner = inner
        self._cache = cache
        from callguard.judge.prompts import PROMPT_VERSION

        self._prompt_version = prompt_version or PROMPT_VERSION
        self.name = inner.name
        self.model = inner.model

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Serve from cache on a hit; otherwise call the inner backend and cache its response."""
        key = cache_key(self._inner.name, self._inner.model, self._prompt_version, req)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        resp = await self._inner.judge(req)
        self._cache.set(key, resp)
        return resp
