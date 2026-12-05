"""OpenAI-compatible chat-completions backend: works with OpenAI, Groq, Gemini's OpenAI endpoint,
Together and Ollama -- anything that serves ``POST {base_url}/chat/completions``.
"""

from __future__ import annotations

import asyncio
import json
import random
from typing import Any

import httpx
from pydantic import ValidationError

from callguard.judge.base import JudgeBatchRequest, JudgeBatchResponse, JudgeError
from callguard.judge.prompts import build_prompt

MAX_HTTP_RETRIES = 3
BASE_BACKOFF_S = 0.5


class OpenAICompatBackend:
    """POSTs to ``{base_url}/chat/completions`` with ``response_format: json_object``, temperature 0.

    A caller may inject its own ``httpx.AsyncClient`` (tests use ``httpx.MockTransport``); otherwise
    one is created per request.
    """

    def __init__(self, base_url: str, model: str, api_key: str | None = None,
                 client: httpx.AsyncClient | None = None, name: str = "openai_compat") -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.name = name
        self._client = client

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

    async def _complete(self, messages: list[dict[str, str]], use_json_format: bool) -> str:
        """POST one chat-completions request, retrying transient HTTP errors with backoff and jitter."""
        payload: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if use_json_format:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0)
        last_exc: Exception | None = None
        try:
            for attempt in range(MAX_HTTP_RETRIES):
                try:
                    resp = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
                    if resp.status_code == 400:
                        raise JudgeError("bad_request", resp.text[:200])
                    if resp.status_code == 429 or resp.status_code >= 500:
                        raise httpx.HTTPStatusError("transient", request=resp.request, response=resp)
                    resp.raise_for_status()
                    data = resp.json()
                    return str(data["choices"][0]["message"]["content"])
                except JudgeError:
                    raise
                except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
                    last_exc = exc
                    if attempt + 1 == MAX_HTTP_RETRIES:
                        break
                    await asyncio.sleep(BASE_BACKOFF_S * (2**attempt) + random.random() * BASE_BACKOFF_S)
            raise JudgeError("http_error", str(last_exc)) from last_exc
        finally:
            if owns_client:
                await client.aclose()
