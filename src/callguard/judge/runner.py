"""Run the judge for one call: split queries into requests, validate every answer, fail closed."""

from __future__ import annotations

import asyncio
from typing import Any

from callguard.judge.base import (
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_TIMEOUT_S,
    JudgeBackend,
    JudgeBatchRequest,
    PolicyQuery,
    judge_and_validate,
)
from callguard.models import Finding, PolicySpec


def split_queries(queries: list[PolicyQuery], mode: str, max_per_request: int) -> list[list[PolicyQuery]]:
    """Chunk queries: ``per_policy`` mode sends one per request, ``batched`` up to ``max_per_request``."""
    size = 1 if mode == "per_policy" else max(1, max_per_request)
    return [queries[i : i + size] for i in range(0, len(queries), size)]


async def judge_call(
    backend: JudgeBackend,
    call_id: str,
    queries: list[PolicyQuery],
    transcript: list[tuple[int, str, str]],
    context: dict[str, Any],
    policies: dict[str, PolicySpec],
    mode: str = "batched",
    max_per_request: int = 6,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> tuple[list[Finding], int]:
    """Judge ``queries`` for one call; returns (one finding per query, number of requests sent)."""
    chunks = split_queries(queries, mode, max_per_request)
    reqs = [JudgeBatchRequest(call_id=call_id, queries=c, transcript=transcript, context=context) for c in chunks]
    results = await asyncio.gather(
        *(judge_and_validate(backend, r, policies, min_confidence, timeout_s) for r in reqs)
    )
    return [f for r in results for f in r], len(reqs)
