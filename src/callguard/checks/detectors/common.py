"""Helpers shared by the Layer 2 detectors."""

from __future__ import annotations

from callguard.checks.base import CheckContext
from callguard.models import Evidence, Speaker, Turn

QUOTE_MAX = 160


def speaker_ok(wanted: str, actual: Speaker) -> bool:
    """True if a turn by ``actual`` is in scope for a lexicon speaker ``wanted``."""
    return wanted == "any" or wanted == actual.value


def agent_turns(ctx: CheckContext) -> list[Turn]:
    """The call's agent turns in order."""
    return [t for t in ctx.call.turns if t.speaker == Speaker.AGENT]


def quote_of(ctx: CheckContext, turn_idx: int, start: int = 0, end: int | None = None) -> Evidence:
    """Evidence for a span of a redacted turn (the quote is always a substring of it)."""
    text = ctx.redacted_turns[turn_idx]
    q = text[start:end] if end is not None else text[start:]
    return Evidence(turn_idx=turn_idx, quote=q[:QUOTE_MAX])
