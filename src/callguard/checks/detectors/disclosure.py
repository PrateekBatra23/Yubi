"""detector.disclosure: recording (P05) and AI (P06) disclosure in the first N agent turns."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.common import agent_turns, quote_of
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.models import CheckResult, Layer, Outcome


@register("detector.disclosure")
class DisclosureCheck:
    """Look for a disclosure phrase of ``kind`` (recording or ai) in the first N agent turns.

    A missing disclosure is a violation with the first agent turn as evidence. Recording
    consent already obtained on the record satisfies the recording disclosure.
    """

    name: ClassVar[str] = "detector.disclosure"
    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ("kind", "first_n_agent_turns")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Return PASS, VIOLATION or N/A for the disclosure of the configured kind."""
        kind = str(ctx.params["kind"])
        n = int(ctx.params["first_n_agent_turns"])
        turns = agent_turns(ctx)
        if not turns:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no agent turn")])
        if kind == "recording" and ctx.call.consent.recording_consent_obtained is True:
            return CheckResult(findings=[make_finding(ctx, self.name, self.layer, Outcome.PASS, 1.0,
                                                      "recording consent already obtained",
                                                      [quote_of(ctx, turns[0].idx)])])
        lex = load_lexicon(str(ctx.params.get("lexicon", "disclosure")))
        for t in turns[:n]:
            hits = [m for m in lex.scan(ctx.redacted_turns[t.idx], {kind})]
            if hits:
                best = max(hits, key=lambda m: m.entry.weight)
                return CheckResult(findings=[make_finding(
                    ctx, self.name, self.layer, Outcome.PASS, best.entry.weight,
                    f"{kind} disclosure found in agent turn {t.idx}",
                    [quote_of(ctx, t.idx, best.start, best.end)])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
            f"no {kind} disclosure in the first {n} agent turns", [quote_of(ctx, turns[0].idx)])])
