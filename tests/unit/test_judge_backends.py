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
def fast_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """No real sleeping in retry tests."""
    monkeypatch.setattr(openai_compat, "BASE_BACKOFF_S", 0.0)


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


def test_rate_limit_retries_then_fails_closed() -> None:
    """429 is retried three times with backoff, then http_error."""
    calls = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text="slow down")

    out = asyncio.run(judge_and_validate(backend(handler), REQ, {p.id: p for p in PACK.policies}))
    assert len(calls) == 3 and out[0].outcome == Outcome.UNVERIFIED and out[0].rationale == "judge_error:http_error"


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
