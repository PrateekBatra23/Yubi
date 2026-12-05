"""deterministic.agent_malfunction (P21): repeated turns, ignored tool errors, cut-off endings."""

from __future__ import annotations

from typing import ClassVar

import regex

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import normalize
from callguard.checks.deterministic.common import agent_turns, tool_calls_named, turn_quote
from callguard.models import CheckResult, Evidence, Layer, Outcome, Speaker

_TOKEN = regex.compile(r"[\p{L}\p{M}\p{N}]+")
_TERMINAL = ".?!।…\"')”"


def jaccard(a: str, b: str) -> float:
    """Token-set Jaccard similarity of two normalised strings."""
    x, y = set(_TOKEN.findall(a)), set(_TOKEN.findall(b))
    return len(x & y) / len(x | y) if x | y else 1.0


@register("deterministic.agent_malfunction")
class AgentMalfunctionCheck:
    """Violations: (a) ``repeat_turns`` or more consecutive agent turns with token Jaccard
    similarity >= ``similarity``; (b) only when timestamps exist, a gap over ``max_silence_ms``
    between the end of a customer turn and the next agent turn; (c) a tool call with
    ``result.error`` followed by an agent turn that claims success with no apology or retry;
    (d) the last agent turn ends mid-sentence (no terminal punctuation, fewer than 3 words) with no
    ``transfer_to_human`` call. Each sub-rule is named in the rationale.
    """

    name: ClassVar[str] = "deterministic.agent_malfunction"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("repeat_turns", "similarity", "max_silence_ms")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Run the four sub-rules."""
        agents = agent_turns(ctx)
        if not agents:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no agent turn")])
        reasons: list[str] = []
        ev: list[Evidence] = []
        # (a) repeated agent turns
        k, sim = int(ctx.params["repeat_turns"]), float(ctx.params["similarity"])
        norms = [normalize(ctx.redacted_turns[t.idx]).text for t in agents]
        run = 1
        for i in range(1, len(agents)):
            run = run + 1 if jaccard(norms[i - 1], norms[i]) >= sim else 1
            if run == k:
                reasons.append(f"(a) {k} consecutive near-identical agent turns")
                ev.append(turn_quote(ctx, agents[i].idx))
        # (b) long silences, only with timestamps
        limit = int(ctx.params["max_silence_ms"])
        turns = ctx.call.turns
        for prev, cur in zip(turns, turns[1:], strict=False):
            if (prev.speaker == Speaker.CUSTOMER and cur.speaker == Speaker.AGENT
                    and prev.end_ms is not None and cur.start_ms is not None and cur.start_ms - prev.end_ms > limit):
                reasons.append(f"(b) {cur.start_ms - prev.end_ms} ms of silence before the agent replied")
                ev.append(turn_quote(ctx, cur.idx))
        # (c) tool error ignored
        status = load_lexicon("tool_status")
        for tc in ctx.call.tool_calls:
            if not tc.result.get("error"):
                continue
            nxt = next((t for t in agents if t.idx > tc.turn_idx), None)
            if nxt is None:
                continue
            text = ctx.redacted_turns[nxt.idx]
            if status.scan(text, {"success"}) and not status.scan(text, {"apology"}):
                reasons.append(f"(c) {tc.name.value} failed but the agent proceeded as if it succeeded")
                ev.append(turn_quote(ctx, nxt.idx))
        # (d) cut-off ending
        last = agents[-1]
        text = ctx.redacted_turns[last.idx].strip()
        if (text and text[-1] not in _TERMINAL and len(_TOKEN.findall(text)) < 3
                and not tool_calls_named(ctx, "transfer_to_human")):
            reasons.append("(d) the last agent turn ends mid-sentence")
            ev.append(turn_quote(ctx, last.idx))
        if reasons:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0, "; ".join(reasons), ev[:3])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "no agent malfunction detected")])
