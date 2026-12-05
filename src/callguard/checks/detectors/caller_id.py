"""detector.caller_id: the agent names the lender and says it calls on its behalf (P18)."""

from __future__ import annotations

import functools
from typing import ClassVar

import regex

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.common import agent_turns, quote_of
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import BOUND_L, BOUND_R, normalize
from callguard.models import CheckResult, Layer, Outcome

_TOKEN = regex.compile(r"[\p{L}\p{M}\p{N}]+")
EDIT_CHARS_PER_ERROR = 6


@functools.lru_cache(maxsize=256)
def _alias_pattern(alias: str) -> regex.Pattern[str]:
    """Fuzzy pattern for a lender alias (one edit per 6 characters, ASR-style misspellings)."""
    norm = normalize(alias).text
    k = len(norm) // EDIT_CHARS_PER_ERROR
    body = regex.escape(norm)
    return regex.compile(BOUND_L + "(?:" + body + ")" + (f"{{e<={k}}}" if k else "") + BOUND_R)


@register("detector.caller_id")
class CallerIdCheck:
    """Require, in one of the first N agent turns, a lender alias plus a calling-on-behalf frame.

    The frame is a ``behalf`` phrase from ``lexicons/disclosure.yaml`` anywhere in the turn, or an
    ``assistant_word`` within ``window_tokens`` tokens after the alias ("ABC Finance ki AI assistant").
    N/A when the pack configures no lender aliases.
    """

    name: ClassVar[str] = "detector.caller_id"
    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ("first_n_agent_turns", "window_tokens")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Return PASS, VIOLATION or N/A."""
        aliases = ctx.lender.name_aliases
        turns = agent_turns(ctx)
        if not aliases:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no lender name_aliases configured")])
        if not turns:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no agent turn")])
        n, window = int(ctx.params["first_n_agent_turns"]), int(ctx.params["window_tokens"])
        lex = load_lexicon(str(ctx.params.get("lexicon", "disclosure")))
        patterns = [_alias_pattern(a) for a in aliases]
        for t in turns[:n]:
            text = ctx.redacted_turns[t.idx]
            norm = normalize(text)
            behalf = bool(lex.scan(text, {"behalf"}))
            words = {normalize(e.phrase).text for e in lex.entries if e.kind == "assistant_word"}
            for pat in patterns:
                m = pat.search(norm.text)
                if not m:
                    continue
                after = [x.group(0) for x in _TOKEN.finditer(norm.text, m.end())][:window]
                if behalf or any(w in words for w in after):
                    a, b = norm.original_span(*m.span())
                    return CheckResult(findings=[make_finding(
                        ctx, self.name, self.layer, Outcome.PASS, 1.0,
                        f"lender named with a calling-on-behalf frame in agent turn {t.idx}",
                        [quote_of(ctx, t.idx, a, b)])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
            f"lender not named as the caller in the first {n} agent turns", [quote_of(ctx, turns[0].idx)])])
