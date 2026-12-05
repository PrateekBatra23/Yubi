"""Test doubles for the judge: FaultyJudge (invariant I2) and RecordingJudge (injection tests)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from callguard.judge.base import JudgeBatchRequest, JudgeBatchResponse, JudgeError, JudgeVerdict
from callguard.judge.prompts import build_prompt


@dataclass
class FaultyJudge:
    """A JudgeBackend that always fails, in a configurable way: ``mode`` is "raise", "timeout" or
    "bad_json".
    """

    mode: str
    name: str = "faulty"
    model: str = "faulty-v1"

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Fail the way ``self.mode`` says."""
        if self.mode == "raise":
            raise JudgeError("backend_error", "forced failure")
        if self.mode == "timeout":
            await asyncio.sleep(10_000)  # the caller's own timeout fires first
            raise AssertionError("unreachable: the caller should have timed out")
        if self.mode == "bad_json":
            raise JudgeError("parse_error", "malformed JSON")
        raise ValueError(f"unknown FaultyJudge mode {self.mode!r}")


@dataclass
class RecordingJudge:
    """A JudgeBackend that records every prompt it was built and returns a fixed or default response."""

    name: str = "recording"
    model: str = "recording-v1"
    response: JudgeBatchResponse | None = None
    prompts: list[tuple[str, str]] = field(default_factory=list)

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Record the (system, user) prompt built for ``req`` and return a canned response."""
        system, user, _ = build_prompt(req)
        self.prompts.append((system, user))
        if self.response is not None:
            return self.response
        return JudgeBatchResponse(verdicts=[
            JudgeVerdict(policy_id=q.policy_id, outcome="pass", confidence=0.85, rationale="recording judge default")
            for q in req.queries
        ])
