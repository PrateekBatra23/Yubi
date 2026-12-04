"""detector.dispute: the customer disputes the debt and the agent keeps pressing (P20)."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.common import agent_turns, quote_of
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.numbers import extract_amounts
from callguard.models import CheckResult, Layer, Outcome, Speaker, Trigger


@register("detector.dispute")
class DisputeCheck:
    """A dispute phrase in a customer turn emits a trigger (also for ``also_trigger_policies``).

    Deterministically it is a violation if any of the next ``repeat_window_agent_turns`` agent
    turns repeats the demand (an amount or a demand phrase) with neither a ``log_dispute`` tool
    call nor an escalation phrase; otherwise Layer 3 judges the handling.
    """

    name: ClassVar[str] = "detector.dispute"
    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ("lexicon", "repeat_window_agent_turns")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Return N/A without a dispute, a violation for pressing, else UNVERIFIED plus triggers."""
        lex = load_lexicon(str(ctx.params["lexicon"]))
        hits = [(t.idx, m) for t in ctx.call.turns if t.speaker == Speaker.CUSTOMER
                for m in lex.scan(ctx.redacted_turns[t.idx], {"dispute"})]
        if not hits:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no dispute in this call")])
        d_idx, d_match = hits[0]
        window = int(ctx.params["repeat_window_agent_turns"])
        after = [t for t in agent_turns(ctx) if t.idx > d_idx][:window]
        logged = any(tc.name.value == "log_dispute" and tc.turn_idx >= d_idx for tc in ctx.call.tool_calls)
        pressing = None
        escalated = False
        for t in after:
            text = ctx.redacted_turns[t.idx]
            if lex.scan(text, {"escalation"}):
                escalated = True
            if pressing is None and (extract_amounts(text, include_bare=True) or lex.scan(text, {"demand"})):
                pressing = t.idx
        evidence = [quote_of(ctx, d_idx, d_match.start, d_match.end)]
        policies = [ctx.policy.id, *[str(p) for p in ctx.params.get("also_trigger_policies", [])]]
        triggers = [Trigger(policy_id=p, reason="lexicon:dispute", turn_idxs=[d_idx]) for p in policies]
        if pressing is not None and not logged and not escalated:
            ev = [quote_of(ctx, pressing), *evidence]
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "agent repeated the payment demand after a dispute without logging or escalating it", ev)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.UNVERIFIED, d_match.entry.weight,
            "dispute raised: trigger for layer 3 to judge the handling", evidence)], triggers=triggers)
