"""Helpers shared by the Layer 1 checks."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation
from typing import Any

import regex

from callguard.checks.base import CheckContext
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import normalize
from callguard.checks.detectors.numbers import DateMatch, extract_amounts, extract_dates
from callguard.models import Evidence, Speaker, ToolCall, Turn

QUOTE_MAX = 160
_NONSPACE = regex.compile(r"\S+")
MIN_BARE_AMOUNT = 100  # bare numbers below this (days, counts) are not treated as money


def hhmm(s: str) -> time:
    """Parse "HH:MM" or "HH:MM:SS"."""
    parts = [int(p) for p in str(s).split(":")] + [0, 0]
    return time(parts[0], parts[1], parts[2])


def agent_turns(ctx: CheckContext) -> list[Turn]:
    """The agent's turns in order."""
    return [t for t in ctx.call.turns if t.speaker == Speaker.AGENT]


def turn_quote(ctx: CheckContext, idx: int, start: int = 0, end: int | None = None) -> Evidence:
    """Evidence quoting part of a redacted turn."""
    text = ctx.redacted_turns[idx]
    return Evidence(turn_idx=idx, quote=(text[start:end] if end is not None else text[start:])[:QUOTE_MAX])


def to_decimal(v: Any) -> Decimal | None:
    """Parse a tool-argument amount."""
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def to_date(v: Any) -> date | None:
    """Parse a tool-argument date."""
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


def close_enough(a: Decimal, b: Decimal, tol_abs: float, tol_pct: float) -> bool:
    """True if ``a`` is within max(tol_abs, tol_pct * |b|) of ``b``."""
    return abs(float(a - b)) <= max(tol_abs, tol_pct * abs(float(b)))


def date_matches(found: DateMatch, want: date) -> bool:
    """A stated date matches ``want`` (day and month only when the year was not spoken)."""
    if found.year is not None:
        return found.to_date() == want
    return (found.day, found.month) == (want.day, want.month)


def tool_calls_named(ctx: CheckContext, *names: str) -> list[ToolCall]:
    """Tool calls whose name is one of ``names``."""
    return [tc for tc in ctx.call.tool_calls if tc.name.value in names]


def first_verified_turn(ctx: CheckContext) -> int | None:
    """Turn index of the first successful verify_identity call."""
    ts = [tc.turn_idx for tc in ctx.call.tool_calls
          if tc.name.value == "verify_identity" and tc.result.get("verified") is True]
    return min(ts) if ts else None


@dataclass(frozen=True)
class OwedItem:
    """An amount or date an agent turn states as owed (positions in the redacted original)."""

    kind: str  # "amount" or "date"
    amount: Decimal | None
    date: DateMatch | None
    start: int
    end: int


def owed_items(redacted: str, window_tokens: int, kinds: frozenset[str] = frozenset({""})) -> list[OwedItem]:
    """Amounts and absolute dates with a ``money_frames`` word of one of ``kinds`` nearby.

    The default kind (``""``) is the owed-amount frames (due, pending, EMI, baaki ...); P09 also
    passes ``kind: debt_word`` (loan) to catch a debt word next to an amount or date. Bare numbers
    below ``MIN_BARE_AMOUNT`` are ignored so "3 days pending" is not an amount.
    """
    n = normalize(redacted)
    t = n.text
    frames = [m for m in load_lexicon("money_frames").scan(t) if m.entry.kind in kinds]
    if not frames:
        return []
    starts = [m.start() for m in _NONSPACE.finditer(t)]

    def ti(pos: int) -> int:
        return bisect.bisect_right(starts, pos) - 1

    ftoks = [ti(f.start) for f in frames]

    def near(pos: int) -> bool:
        k = ti(pos)
        return any(abs(k - f) <= window_tokens for f in ftoks)

    out: list[OwedItem] = []
    for a in extract_amounts(t, include_bare=True):
        if (a.explicit or a.value >= MIN_BARE_AMOUNT) and near(a.start):
            s, e = n.original_span(a.start, a.end)
            out.append(OwedItem("amount", a.value, None, s, e))
    for d in extract_dates(t):
        if near(d.start):
            s, e = n.original_span(d.start, d.end)
            out.append(OwedItem("date", None, d, s, e))
    return sorted(out, key=lambda x: x.start)
