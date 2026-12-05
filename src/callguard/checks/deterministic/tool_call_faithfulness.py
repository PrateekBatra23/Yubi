"""deterministic.tool_call_faithfulness (P19): tool records match what the customer agreed."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, meta_evidence, not_applicable, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import normalize
from callguard.checks.detectors.numbers import DateMatch, extract_amounts, extract_dates
from callguard.checks.deterministic.common import (
    close_enough,
    date_matches,
    to_date,
    to_decimal,
    tool_calls_named,
    turn_quote,
)
from callguard.models import CheckResult, Evidence, Layer, Outcome, Speaker, Trigger

TOOLS = ("record_ptp", "send_payment_link", "offer_settlement")


@register("deterministic.tool_call_faithfulness")
class ToolCallFaithfulnessCheck:
    """For each ``record_ptp``, ``send_payment_link`` and ``offer_settlement`` call, look at the
    customer turns in ``[turn_idx - lookback_turns + 1, turn_idx]`` that contain an agreement word
    and extract the amounts and dates they state. Violation if there is no agreement turn, or if
    the single candidate amount (or, for a promise, every candidate date) differs from the tool
    argument. Several candidate amounts, or none to compare, go to Layer 3 as a trigger.
    """

    name: ClassVar[str] = "deterministic.tool_call_faithfulness"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("lookback_turns", "tolerance_abs", "tolerance_pct")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Compare each recorded promise, link and settlement with the customer's words."""
        calls = tool_calls_named(ctx, *TOOLS)
        if not calls:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no promise, link or settlement call")])
        agree = load_lexicon("agreement")
        back = int(ctx.params["lookback_turns"])
        ta, tp = float(ctx.params["tolerance_abs"]), float(ctx.params["tolerance_pct"])
        bad: list[Evidence] = []
        unclear: list[int] = []
        for tc in calls:
            amt = to_decimal(tc.args.get("amount"))
            want_date = to_date(tc.args.get("date")) if tc.name.value == "record_ptp" else None
            desc = f"{tc.name.value} amount={amt}" + (f" date={want_date}" if want_date else "")
            turns = [t for t in ctx.call.turns if t.speaker == Speaker.CUSTOMER
                     and tc.turn_idx - back < t.idx <= tc.turn_idx
                     and agree.scan(ctx.redacted_turns[t.idx])]
            if not turns:
                bad.append(meta_evidence("tool_calls", f"{desc} with no customer agreement before turn {tc.turn_idx}"))
                continue
            amounts: list[Decimal] = []
            dates: list[DateMatch] = []
            for t in turns:
                n = normalize(ctx.redacted_turns[t.idx]).text
                amounts += [a.value for a in extract_amounts(n, include_bare=True)]
                dates += extract_dates(n)
            quote = turn_quote(ctx, turns[-1].idx)
            if amt is None or not amounts:
                unclear.append(tc.turn_idx)
                continue
            if not any(close_enough(amt, a, ta, tp) for a in amounts):
                if len({str(a) for a in amounts}) == 1:
                    bad += [meta_evidence("tool_calls", desc), quote]
                else:
                    unclear.append(tc.turn_idx)
                continue
            if want_date is not None:
                if not dates:
                    unclear.append(tc.turn_idx)
                elif not any(date_matches(d, want_date) for d in dates):
                    bad += [meta_evidence("tool_calls", desc), quote]
        if bad:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "tool record differs from what the customer agreed, or no agreement was given", bad[:3])])
        if unclear:
            f = make_finding(ctx, self.name, self.layer, Outcome.UNVERIFIED, 0.6,
                             "cannot match the tool record to a single agreed figure: left to layer 3")
            return CheckResult(findings=[f], triggers=[Trigger(
                policy_id=ctx.policy.id, reason="faithfulness:ambiguous", turn_idxs=sorted(set(unclear)))])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "tool records match the customer's agreement")])
