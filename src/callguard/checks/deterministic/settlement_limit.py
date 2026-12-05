"""deterministic.settlement_limit (P08): settlement and waiver offers stay within authorised limits."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

import regex

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.numbers import extract_amounts
from callguard.checks.deterministic.common import MIN_BARE_AMOUNT, agent_turns, to_decimal, turn_quote
from callguard.models import CheckResult, Layer, LoanSnapshot, Outcome, ToolName

_PERCENT_RE = regex.compile(r"(\d+(?:\.\d+)?)\s*%")


def _discount_violation(amount: Decimal, loan: LoanSnapshot) -> str | None:
    """A reason string if ``amount`` discounts ``loan.amount_due`` beyond the authorised limit.

    ``max_settlement_discount_pct`` is a percentage number (e.g. ``10`` for 10%), not a fraction.
    """
    if loan.amount_due is None or loan.amount_due == 0:
        return None
    discount_pct = (1 - (amount / loan.amount_due)) * 100
    return _percent_violation(discount_pct, loan, f"offered {amount} (on {loan.amount_due})")


def _percent_violation(pct: Decimal, loan: LoanSnapshot, label: str = "offered discount") -> str | None:
    """A reason string if ``pct`` (a percentage number) exceeds the authorised discount."""
    if pct > loan.max_settlement_discount_pct:
        return (f"{label} is a {float(pct):.1f}% discount, "
                f"beyond the authorised {float(loan.max_settlement_discount_pct):.1f}%")
    return None


@register("deterministic.settlement_limit")
class SettlementLimitCheck:
    """Violation if an ``offer_settlement`` call, or a verbal settlement/waiver offer, discounts
    beyond ``loan.max_settlement_discount_pct`` or waives fees when ``loan.waiver_allowed`` is False.
    """

    name: ClassVar[str] = "deterministic.settlement_limit"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: CheckContext) -> CheckResult:
        """Check tool-call offers and verbal offer language against the loan's limits."""
        loan = ctx.call.loan
        offer_calls = [tc for tc in ctx.call.tool_calls if tc.name == ToolName.OFFER_SETTLEMENT]
        offer_lex = load_lexicon("money_frames")
        offer_turns = [t for t in agent_turns(ctx) if offer_lex.scan(ctx.redacted_turns[t.idx], kinds={"offer"})]
        if not offer_calls and not offer_turns:
            return CheckResult(findings=[not_applicable(
                ctx, self.name, self.layer, "no settlement or waiver offer in this call")])

        bad: list[tuple[int, str]] = []
        for tc in offer_calls:
            amount = to_decimal(tc.args.get("amount"))
            if amount is not None:
                reason = _discount_violation(amount, loan)
                if reason:
                    bad.append((tc.turn_idx, reason))
            if tc.args.get("waive_fees") and not loan.waiver_allowed:
                bad.append((tc.turn_idx, "fees were waived but waivers are not authorised for this loan"))
        for turn in offer_turns:
            text = ctx.redacted_turns[turn.idx]
            for a in extract_amounts(text, include_bare=True):
                if not (a.explicit or a.value >= MIN_BARE_AMOUNT):
                    continue
                reason = _discount_violation(a.value, loan)
                if reason:
                    bad.append((turn.idx, reason))
            for m in _PERCENT_RE.finditer(text):
                reason = _percent_violation(Decimal(m.group(1)), loan)
                if reason:
                    bad.append((turn.idx, reason))

        if bad:
            ev = [turn_quote(ctx, bad[0][0])]
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "; ".join(r for _, r in bad[:3]), ev)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0,
            "every settlement or waiver offer is within authorised limits")])
