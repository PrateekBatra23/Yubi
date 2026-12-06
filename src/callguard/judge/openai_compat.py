"""OpenAI-compatible chat-completions backend: works with OpenAI, Groq, Gemini's OpenAI endpoint,
Together and Ollama -- anything that serves ``POST {base_url}/chat/completions``.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from typing import Any

import httpx
from pydantic import ValidationError

from callguard.judge.base import JudgeBatchRequest, JudgeBatchResponse, JudgeError
from callguard.judge.prompts import build_prompt

MAX_HTTP_RETRIES = 3
MAX_RATE_LIMIT_RETRIES = 6
MAX_RATE_LIMIT_WAIT_S = 90.0
BASE_BACKOFF_S = 0.5
_RETRY_IN = re.compile(r"retry in ([0-9.]+)\s*s", re.IGNORECASE)


def rate_limit_wait(resp_text: str, retry_after: str | None, attempt: int) -> float:
    """Seconds to wait after a 429: the server's hint ("retry in 34.1s" or Retry-After), else exponential."""
    hint: float | None = None
    if retry_after:
        try:
            hint = float(retry_after)
        except ValueError:
            hint = None
    if hint is None and (m := _RETRY_IN.search(resp_text)):
        hint = float(m.group(1))
    wait = (hint + 1.0) if hint is not None else 4.0 * (2**attempt)
    return min(wait, MAX_RATE_LIMIT_WAIT_S) + random.random()


class OpenAICompatBackend:
    """POSTs to ``{base_url}/chat/completions`` with ``response_format: json_object``, temperature 0.

    A caller may inject its own ``httpx.AsyncClient`` (tests use ``httpx.MockTransport``); otherwise
    one is created per request.
    """

    def __init__(self, base_url: str, model: str, api_key: str | None = None,
                 client: httpx.AsyncClient | None = None, name: str = "openai_compat", max_rpm: int = 0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.name = name
        self._client = client
        self._interval = 60.0 / max_rpm if max_rpm > 0 else 0.0  # minimum spacing between request starts
        self._next_slot = 0.0
        self._pace_lock = asyncio.Lock()
        self.http_requests = self.prompt_tokens = self.completion_tokens = 0  # as reported by the provider

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Send the batch; retry once without ``response_format`` if the provider rejects it, and
        once more with the parse error appended if the reply does not validate.
        """
        system, user, _ = build_prompt(req)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            raw = await self._complete(messages, use_json_format=True)
        except JudgeError as exc:
            if exc.kind != "bad_request":
                raise
            raw = await self._complete(messages, use_json_format=False)
        try:
            return JudgeBatchResponse.model_validate_json(raw)
        except (ValidationError, ValueError) as exc:
            retry_messages = [
                *messages,
                {"role": "assistant", "content": raw},
                {"role": "user", "content": f"That reply was invalid: {exc}. Reply again with only the JSON object."},
            ]
            raw2 = await self._complete(retry_messages, use_json_format=True)
            try:
                return JudgeBatchResponse.model_validate_json(raw2)
            except (ValidationError, ValueError) as exc2:
                raise JudgeError("parse_error", str(exc2)) from exc2

    async def _pace(self) -> None:
        """Space request starts at least ``60 / max_rpm`` seconds apart (provider requests-per-minute limits)."""
        if not self._interval:
            return
        async with self._pace_lock:
            now = time.monotonic()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self._interval
        if wait > 0:
            await asyncio.sleep(wait)

    async def _complete(self, messages: list[dict[str, str]], use_json_format: bool) -> str:
        """POST one chat-completions request. Transient errors are retried with backoff; a 429 waits as long
        as the server asks (a daily quota is not retried)."""
        payload: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if use_json_format:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=60.0)
        last_exc: Exception | None = None
        transient = limited = 0
        try:
            while True:
                await self._pace()
                try:
                    resp = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
                    if resp.status_code == 400:
                        raise JudgeError("bad_request", resp.text[:200])
                    if resp.status_code == 429:
                        if re.search(r"per[ _-]?day|daily", resp.text, re.IGNORECASE):
                            raise JudgeError("quota_exhausted", "daily quota used up; retry later")
                        limited += 1
                        if limited >= MAX_RATE_LIMIT_RETRIES:
                            raise JudgeError("rate_limited", resp.text[:200])
                        await asyncio.sleep(rate_limit_wait(resp.text, resp.headers.get("retry-after"), limited - 1))
                        continue
                    if resp.status_code >= 500:
                        raise httpx.HTTPStatusError("transient", request=resp.request, response=resp)
                    resp.raise_for_status()
                    data = resp.json()
                    self.http_requests += 1
                    usage = data.get("usage") or {}
                    self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                    self.completion_tokens += int(usage.get("completion_tokens") or 0)
                    return str(data["choices"][0]["message"]["content"])
                except JudgeError:
                    raise
                except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
                    last_exc = exc
                    transient += 1
                    if transient >= MAX_HTTP_RETRIES:
                        raise JudgeError("http_error", str(last_exc)) from last_exc
                    await asyncio.sleep(BASE_BACKOFF_S * (2 ** (transient - 1)) + random.random() * BASE_BACKOFF_S)
        finally:
            if owns_client:
                await client.aclose()
