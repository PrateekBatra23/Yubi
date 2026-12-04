"""detector.lexicon: scan turns for lexicon phrases (P10, P11, P12, P13, P15)."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, register
from callguard.checks.detectors.common import quote_of, speaker_ok
from callguard.checks.detectors.lexicon_data import Match, load_lexicon
from callguard.models import CheckResult, Evidence, Layer, Outcome, Speaker, Trigger

DIRECT_FINDING_WEIGHT = 0.9


@register("detector.lexicon")
class LexiconCheck:
    """Lexicon detector.

    Params: ``lexicon`` (name), ``emit`` (``finding`` or ``trigger``), optional ``speaker`` to
    restrict scanned turns, optional ``applies_on_hit`` (N/A unless something matched). With
    ``emit: finding`` an un-negated entry of weight >= 0.9 is a violation; every other hit
    (soft weight, negated, or ``emit: trigger``) asks Layer 3 to decide.
    """

    name: ClassVar[str] = "detector.lexicon"
    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ("lexicon", "emit")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Scan the call and return a finding, plus a trigger when Layer 3 should look."""
        lex = load_lexicon(str(ctx.params["lexicon"]))
        emit = str(ctx.params["emit"])
        scope = str(ctx.params.get("speaker", lex.speaker))
        direct: list[tuple[int, Match]] = []
        soft: list[tuple[int, Match]] = []
        flags: list[str] = []
        for turn in ctx.call.turns:
            if not speaker_ok(scope, turn.speaker):
                continue
            for m in lex.scan(ctx.redacted_turns[turn.idx], check_negation=True):
                want = m.entry.speaker
                if want != "any" and want != turn.speaker.value:
                    continue
                if m.entry.kind == "leak":
                    continue  # agent-side leak phrases belong to detector.pii_leak
                if m.entry.wellbeing and "wellbeing" not in flags:
                    flags.append("wellbeing")
                if emit == "finding" and m.entry.weight >= DIRECT_FINDING_WEIGHT and not m.negated:
                    direct.append((turn.idx, m))
                else:
                    soft.append((turn.idx, m))
        n = self.name
        if direct:
            best = max(direct, key=lambda x: x[1].entry.weight)
            ev = _evidence(ctx, direct)
            f = make_finding(ctx, n, self.layer, Outcome.VIOLATION, best[1].entry.weight,
                             f"lexicon {lex.name}: '{best[1].entry.phrase}'", ev)
            return CheckResult(findings=[f], flags=flags)
        if soft:
            top = max(m.entry.weight for _, m in soft)
            f = make_finding(ctx, n, self.layer, Outcome.UNVERIFIED, top,
                             f"lexicon {lex.name}: trigger for layer 3", _evidence(ctx, soft))
            trig = Trigger(policy_id=ctx.policy.id, reason=f"lexicon:{lex.name}",
                           turn_idxs=sorted({i for i, _ in soft}))
            return CheckResult(findings=[f], triggers=[trig], flags=flags)
        if ctx.params.get("applies_on_hit"):
            return CheckResult(findings=[make_finding(ctx, n, self.layer, Outcome.NOT_APPLICABLE, 1.0,
                                                      f"no {lex.name} trigger in this call")])
        return CheckResult(findings=[make_finding(ctx, n, self.layer, Outcome.PASS, 1.0,
                                                  f"no {lex.name} match")])


def _evidence(ctx: CheckContext, hits: list[tuple[int, Match]]) -> list[Evidence]:
    """One evidence item per hit (first three), quoting the matched span."""
    seen: set[tuple[int, int]] = set()
    out: list[Evidence] = []
    for idx, m in sorted(hits, key=lambda x: (x[0], x[1].start)):
        if (idx, m.start) in seen:
            continue
        seen.add((idx, m.start))
        out.append(quote_of(ctx, idx, m.start, m.end))
        if len(out) == 3:
            break
    return out


__all__ = ["LexiconCheck", "Speaker"]
