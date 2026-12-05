"""A hard cap on the number of real judge requests in one run (protects the API budget)."""

from __future__ import annotations

from callguard.judge.base import JudgeBackend, JudgeBatchRequest, JudgeBatchResponse, JudgeError


class BudgetedJudge:
    """Wraps a backend and refuses requests after ``max_requests`` real calls.

    Wrap the real backend with this and put the response cache OUTSIDE it, so cache hits are free.
    Once the budget is spent every further request fails closed (UNVERIFIED, retryable), never PASS.
    """

    def __init__(self, inner: JudgeBackend, max_requests: int) -> None:
        self._inner = inner
        self.max_requests = max_requests
        self.used = 0
        self.name = inner.name
        self.model = inner.model

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Count the request, or raise ``budget_exhausted`` when the cap is reached."""
        if self.used >= self.max_requests:
            raise JudgeError("budget_exhausted", f"JUDGE_MAX_REQUESTS={self.max_requests} reached in this run")
        self.used += 1
        return await self._inner.judge(req)
