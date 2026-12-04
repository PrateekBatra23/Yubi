"""detector.dnc_request: "don't call me at this time" requests (P02)."""

from __future__ import annotations

from datetime import time
from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.common import quote_of
from callguard.checks.detectors.lexicon_data import contains_phrase, load_lexicon
from callguard.models import CheckResult, DetectedRequests, Layer, Outcome, Speaker, TimeWindow, Trigger


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@register("detector.dnc_request")
class DncRequestCheck:
    """Parse a customer's do-not-call request into a stored window.

    The day-part hours and the words naming them live in ``lexicons/dnc_request.yaml``. A request
    without a recognisable time yields a P02 trigger; P02 has no semantic check, so the call ends
    UNVERIFIED and a human records the window. A parsed request is stored for later calls and
    says nothing about this call (N/A).
    """

    name: ClassVar[str] = "detector.dnc_request"
    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ("lexicon",)

    def run(self, ctx: CheckContext) -> CheckResult:
        """Find requests and parse them."""
        lex = load_lexicon(str(ctx.params["lexicon"]))
        hours: dict[str, list[str]] = lex.raw.get("dayparts", {})
        words: dict[str, list[str]] = lex.raw.get("daypart_words", {})
        windows: list[TimeWindow] = []
        unparsed: list[int] = []
        evidence = []
        for t in ctx.call.turns:
            if t.speaker != Speaker.CUSTOMER:
                continue
            text = ctx.redacted_turns[t.idx]
            hits = lex.scan(text)
            if not hits:
                continue
            evidence.append(quote_of(ctx, t.idx, hits[0].start, hits[0].end))
            parts = [p for p, ws in words.items() if any(contains_phrase(text, w) for w in ws)]
            if not parts:
                unparsed.append(t.idx)
            for p in parts:
                a, b = hours[p]
                windows.append(TimeWindow(start=_hhmm(a), end=_hhmm(b)))
        n = self.name
        if unparsed:
            f = make_finding(ctx, n, self.layer, Outcome.UNVERIFIED, 0.9,
                             "do-not-call request without a recognisable time: a human must record the window",
                             evidence)
            return CheckResult(findings=[f], triggers=[Trigger(
                policy_id=ctx.policy.id, reason="lexicon:dnc_request", turn_idxs=unparsed)],
                requests=DetectedRequests(dnc_windows=windows))
        if windows:
            return CheckResult(findings=[make_finding(
                ctx, n, self.layer, Outcome.NOT_APPLICABLE, 1.0,
                "do-not-call window recorded for later calls", evidence)],
                requests=DetectedRequests(dnc_windows=windows))
        return CheckResult(findings=[not_applicable(ctx, n, self.layer, "no do-not-call request")])
