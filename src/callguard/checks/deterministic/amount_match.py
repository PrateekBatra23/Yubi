"""deterministic.amount_match (P07): stated owed amounts and dates match the loan snapshot."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, precheck, register
from callguard.checks.deterministic.common import (
    agent_turns,
    close_enough,
    date_matches,
    owed_items,
    turn_quote,
)
from callguard.models import CheckResult, Layer, Outcome


@register("deterministic.amount_match")
class AmountMatchCheck:
    """Every amount and due date an agent states as owed must match the loan snapshot.

    Amounts are compared against ``amount_due``, ``emi_amount``, ``late_fee`` and
    ``amount_due + late_fee`` (whichever are present) within max(``tolerance_abs``,
    ``tolerance_pct`` * target). Stated absolute dates are compared with ``due_date``.
    Settlement-offer language (``money_frames`` kind ``offer``) and customer turns are excluded,
    since ``owed_items`` only matches the default (kind ``""``) owed-amount frames.
    """

    name: ClassVar[str] = "deterministic.amount_match"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("tolerance_abs", "tolerance_pct", "frame_window_tokens")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Scan agent turns for owed amounts/dates and compare them with the loan snapshot."""
        if (na := precheck(ctx, self.name, self.layer)) is not None:
            return na
        loan = ctx.call.loan
        tol_abs, tol_pct = float(ctx.params["tolerance_abs"]), float(ctx.params["tolerance_pct"])
        window = int(ctx.params["frame_window_tokens"])
        targets: list[Decimal] = [loan.late_fee]
        if loan.amount_due is not None:
            targets.append(loan.amount_due)
            targets.append(loan.amount_due + loan.late_fee)
        if loan.emi_amount is not None:
            targets.append(loan.emi_amount)

        bad: list[tuple[int, str]] = []
        found_any = False
        for turn in agent_turns(ctx):
            for item in owed_items(ctx.redacted_turns[turn.idx], window):
                found_any = True
                if item.kind == "amount":
                    assert item.amount is not None
                    if not any(close_enough(item.amount, v, tol_abs, tol_pct) for v in targets):
                        bad.append((turn.idx, f"stated amount {item.amount} matches none of the loan snapshot amounts"))
                elif loan.due_date is not None:
                    assert item.date is not None
                    if not date_matches(item.date, loan.due_date):
                        bad.append((turn.idx, f"stated due date does not match the loan's due date {loan.due_date}"))

        if not found_any:
            return CheckResult(findings=[not_applicable(
                ctx, self.name, self.layer, "no amount or date was stated as owed in this call")])
        if bad:
            ev = [turn_quote(ctx, bad[0][0])]
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "; ".join(r for _, r in bad[:3]), ev)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0,
            "every stated amount and date matches the loan snapshot")])
