"""Anthropic Messages API backend: the model is forced to call one tool whose input is the exact
``JudgeBatchResponse`` shape, so the verdict batch comes back as structured tool input rather than
free text to parse.
"""

from __future__ import annotations

from typing import Any, Protocol, cast

from pydantic import ValidationError

from callguard.judge.base import JudgeBatchRequest, JudgeBatchResponse, JudgeError
from callguard.judge.prompts import build_prompt

TOOL_NAME = "submit_verdicts"


class MessagesClient(Protocol):
    """The slice of the Anthropic SDK this backend needs, so a fake is easy to inject in tests."""

    async def create(self, **kwargs: Any) -> Any:
        """Create a message (the real SDK's ``client.messages.create``)."""
        ...


def _tool_schema() -> dict[str, Any]:
    """The tool's input schema: the exact JudgeBatchResponse shape."""
    return JudgeBatchResponse.model_json_schema()


class AnthropicBackend:
    """Forces the model to call ``submit_verdicts`` via ``tool_choice``.

    A caller may inject a ``messages_client`` (tests use a stub); otherwise one is built from the
    real SDK lazily, so importing this module never requires an API key.
    """

    def __init__(self, model: str, api_key: str | None = None, messages_client: MessagesClient | None = None,
                 name: str = "anthropic") -> None:
        self.model = model
        self.api_key = api_key
        self.name = name
        self._messages = messages_client

    def _client(self) -> MessagesClient:
        if self._messages is not None:
            return self._messages
        from anthropic import AsyncAnthropic

        client: Any = AsyncAnthropic(api_key=self.api_key).messages
        return cast(MessagesClient, client)

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Send the batch and parse the forced tool call's input."""
        system, user, _ = build_prompt(req)
        tool = {"name": TOOL_NAME, "description": "Submit the compliance verdicts.", "input_schema": _tool_schema()}
        try:
            resp = await self._client().create(
                model=self.model, max_tokens=4096, system=system,
                messages=[{"role": "user", "content": user}],
                tools=[tool], tool_choice={"type": "tool", "name": TOOL_NAME},
            )
        except Exception as exc:  # noqa: BLE001 - any SDK/HTTP failure is fail-closed
            raise JudgeError("http_error", str(exc)) from exc
        block = next((b for b in getattr(resp, "content", []) if getattr(b, "type", None) == "tool_use"), None)
        if block is None:
            raise JudgeError("parse_error", "no tool_use block in the response")
        try:
            return JudgeBatchResponse.model_validate(block.input)
        except ValidationError as exc:
            raise JudgeError("parse_error", str(exc)) from exc
