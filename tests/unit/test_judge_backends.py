"""OpenAI-compatible and Anthropic backends, exercised with fake transports (no network)."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from callguard.judge import openai_compat
from callguard.judge.anthropic_backend import AnthropicBackend
from callguard.judge.base import JudgeBatchRequest, JudgeError, PolicyQuery, judge_and_validate
from callguard.judge.openai_compat import OpenAICompatBackend
from callguard.models import Outcome
from tests.helpers import PACK

REQ = JudgeBatchRequest(call_id="c", queries=[PolicyQuery(policy_id="P10", title="t", rubric="r")],
                        transcript=[(0, "agent", "You idiot")])
GOOD = {"verdicts": [{"policy_id": "P10", "outcome": "violation", "confidence": 0.9,
                      "evidence": [{"turn_idx": 0, "quote": "You idiot"}], "rationale": "abuse"}]}


def chat(content: str) -> httpx.Response:
    """A chat-completions response carrying ``content``."""
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def backend(handler: Any) -> OpenAICompatBackend:
    """A backend whose HTTP client is a MockTransport."""
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatBackend("http://llm.test/v1/", "m1", "secret", client=client)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """No real sleeping in retry tests; the requested sleeps are recorded."""
    monkeypatch.setattr(openai_compat, "BASE_BACKOFF_S", 0.0)
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(openai_compat.asyncio, "sleep", fake_sleep)
    return recorded


def test_openai_request_shape_and_parse() -> None:
    """POSTs to /chat/completions with json_object, temperature 0 and the bearer key."""
    seen: list[httpx.Request] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r)
        return chat(json.dumps(GOOD))

    resp = asyncio.run(backend(handler).judge(REQ))
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "http://llm.test/v1/chat/completions"
    assert body["temperature"] == 0 and body["response_format"] == {"type": "json_object"} and body["model"] == "m1"
    assert seen[0].headers["authorization"] == "Bearer secret"
    assert resp.verdicts[0].outcome == "violation"
    assert "<transcript-" in body["messages"][1]["content"]


def test_retries_without_response_format_when_rejected() -> None:
    """A provider that rejects response_format gets one retry without it."""
    bodies: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(r.content))
        return httpx.Response(400, text="response_format unsupported") if "response_format" in bodies[-1] else chat(json.dumps(GOOD))

    asyncio.run(backend(handler).judge(REQ))
    assert len(bodies) == 2 and "response_format" not in bodies[1]


def test_parse_failure_retries_once_with_the_error_appended() -> None:
    """Invalid JSON is retried once; the second prompt includes the assistant's reply and the error."""
    bodies: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(r.content))
        return chat("not json") if len(bodies) == 1 else chat(json.dumps(GOOD))

    resp = asyncio.run(backend(handler).judge(REQ))
    assert resp.verdicts and len(bodies) == 2
    assert bodies[1]["messages"][-2] == {"role": "assistant", "content": "not json"}
    assert "invalid" in bodies[1]["messages"][-1]["content"]


def test_second_parse_failure_is_unverified_through_the_validator() -> None:
    """Two bad replies raise parse_error, which the validator turns into UNVERIFIED."""
    b = backend(lambda r: chat("{bad"))
    with pytest.raises(JudgeError) as e:
        asyncio.run(b.judge(REQ))
    assert e.value.kind == "parse_error"
    out = asyncio.run(judge_and_validate(b, REQ, {p.id: p for p in PACK.policies}))
    assert out[0].outcome == Outcome.UNVERIFIED and out[0].rationale == "judge_error:parse_error"


def test_rate_limit_retries_then_fails_closed(sleeps: list[float]) -> None:
    """A 429 that never clears is retried six times (waiting between), then fails closed as rate_limited."""
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text="slow down")

    out = asyncio.run(judge_and_validate(backend(handler), REQ, {p.id: p for p in PACK.policies}))
    assert len(calls) == 6 and len(sleeps) == 5
    assert out[0].outcome == Outcome.UNVERIFIED and out[0].rationale == "judge_error:rate_limited"


def test_rate_limit_waits_as_long_as_the_server_asks(sleeps: list[float]) -> None:
    """'Please retry in 34.1s' is honoured (plus a second and jitter), then the request succeeds."""
    n = []

    def handler(r: httpx.Request) -> httpx.Response:
        n.append(1)
        if len(n) == 1:
            return httpx.Response(429, text="Quota exceeded per minute. Please retry in 34.1s.")
        return chat(json.dumps(GOOD))

    assert asyncio.run(backend(handler).judge(REQ)).verdicts
    assert len(sleeps) == 1 and 35.0 <= sleeps[0] <= 36.2
    h = httpx.Response(429, headers={"retry-after": "7"}, text="x")
    assert 8.0 <= openai_compat.rate_limit_wait(h.text, h.headers["retry-after"], 0) <= 9.1
    assert openai_compat.rate_limit_wait("no hint", None, 1) >= 8.0  # exponential fallback
    assert openai_compat.rate_limit_wait("retry in 500s", None, 0) <= openai_compat.MAX_RATE_LIMIT_WAIT_S + 1


def test_daily_quota_is_not_retried() -> None:
    """A per-day quota will not clear within the run: fail at once with a clear tag."""
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text="Quota exceeded for metric ..._requests_per_day, limit: 20")

    out = asyncio.run(judge_and_validate(backend(handler), REQ, {p.id: p for p in PACK.policies}))
    assert len(calls) == 1 and out[0].rationale == "judge_error:quota_exhausted"


def test_requests_are_paced_to_the_configured_rpm(sleeps: list[float]) -> None:
    """With max_rpm=60 request starts are at least one second apart."""
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: chat(json.dumps(GOOD))))
    b = OpenAICompatBackend("http://llm.test/v1", "m1", "k", client=client, max_rpm=60)

    async def three() -> None:
        for _ in range(3):
            await b.judge(REQ)

    asyncio.run(three())
    assert len(sleeps) == 2 and sleeps[0] >= 0.9 and sleeps[1] >= 1.9  # no real time passes, so waits accumulate
    assert OpenAICompatBackend("http://x", "m")._interval == 0.0


def test_transient_error_then_success() -> None:
    """A 503 followed by a good reply succeeds."""
    n = []

    def handler(r: httpx.Request) -> httpx.Response:
        n.append(1)
        return httpx.Response(503) if len(n) == 1 else chat(json.dumps(GOOD))

    assert asyncio.run(backend(handler).judge(REQ)).verdicts


def test_missing_choices_is_a_failure_not_a_pass() -> None:
    """A malformed envelope fails closed."""
    out = asyncio.run(judge_and_validate(backend(lambda r: httpx.Response(200, json={})), REQ, {p.id: p for p in PACK.policies}))
    assert out[0].outcome == Outcome.UNVERIFIED


class StubMessages:
    """A stand-in for the Anthropic messages client."""

    def __init__(self, content: list[Any] | Exception) -> None:
        self.content, self.kwargs = content, {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.content, Exception):
            raise self.content
        return SimpleNamespace(content=self.content)


def test_anthropic_forces_the_verdict_tool_and_parses_input() -> None:
    """The model must call the tool; its input is the verdict JSON."""
    stub = StubMessages([SimpleNamespace(type="tool_use", input=GOOD)])
    resp = asyncio.run(AnthropicBackend("claude-x", messages_client=stub).judge(REQ))  # type: ignore[arg-type]
    assert resp.verdicts[0].policy_id == "P10"
    assert stub.kwargs["tool_choice"]["type"] == "tool" and stub.kwargs["tools"][0]["name"] == stub.kwargs["tool_choice"]["name"]
    assert "<transcript-" in stub.kwargs["messages"][0]["content"]


@pytest.mark.parametrize("content", [[SimpleNamespace(type="text", text="hi")], [SimpleNamespace(type="tool_use", input={"verdicts": "x"})], RuntimeError("boom")])
def test_anthropic_failures_are_judge_errors(content: Any) -> None:
    """No tool call, an invalid payload and an SDK error all fail closed."""
    b = AnthropicBackend("claude-x", messages_client=StubMessages(content))  # type: ignore[arg-type]
    out = asyncio.run(judge_and_validate(b, REQ, {p.id: p for p in PACK.policies}))
    assert out[0].outcome == Outcome.UNVERIFIED


def test_provider_reported_token_usage_is_counted() -> None:
    """prompt/completion tokens from the response's usage block are summed per request (for cost measurement)."""
    def handler(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GOOD)}}],
                                         "usage": {"prompt_tokens": 700, "completion_tokens": 50}})

    b = backend(handler)
    asyncio.run(b.judge(REQ))
    asyncio.run(b.judge(REQ))
    assert (b.http_requests, b.prompt_tokens, b.completion_tokens) == (2, 1400, 100)
    quiet = backend(lambda r: chat(json.dumps(GOOD)))  # a provider without a usage block counts zero tokens
    asyncio.run(quiet.judge(REQ))
    assert (quiet.http_requests, quiet.prompt_tokens) == (1, 0)
