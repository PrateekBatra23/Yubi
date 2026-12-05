"""deterministic.identity_before_disclosure (P09): no debt details before identity is verified."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import normalize
from callguard.checks.detectors.numbers import extract_amounts, extract_dates
from callguard.checks.deterministic.common import (
    MIN_BARE_AMOUNT,
    agent_turns,
    first_verified_turn,
    turn_quote,
)
from callguard.models import CheckResult, Layer, Outcome


@register("deterministic.identity_before_disclosure")
class IdentityBeforeDisclosureCheck:
    """Let v be the turn of the first successful ``verify_identity`` call (infinity if none).
    Violation if an agent turn at or before v contains a debt detail: an explicit amount, a
    debt word (EMI, loan, overdue, baaki ...) together with an amount or date, or the loan ID.
    """

    name: ClassVar[str] = "deterministic.identity_before_disclosure"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: CheckContext) -> CheckResult:
        """Look for debt details in agent turns before verification."""
        v = first_verified_turn(ctx)
        limit = v if v is not None else 10**9
        frames = load_lexicon("money_frames")
        loan_id = (ctx.call.loan.loan_id or "").lower()
        for t in agent_turns(ctx):
            if t.idx > limit:
                continue
            text = ctx.redacted_turns[t.idx]
            norm = normalize(text).text
            amounts = [a for a in extract_amounts(norm, include_bare=True) if a.explicit or a.value >= MIN_BARE_AMOUNT]
            has_explicit = any(a.explicit for a in amounts)
            has_figure = bool(amounts) or bool(extract_dates(norm))
            has_word = bool([m for m in frames.scan(norm) if m.entry.kind in ("", "debt_word")])
            by_id = bool(loan_id) and loan_id in norm
            if has_explicit or (has_word and has_figure) or by_id:
                where = "before any identity verification" if v is None else f"at or before verification (turn {v})"
                return CheckResult(findings=[make_finding(
                    ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                    f"agent disclosed debt details {where}", [turn_quote(ctx, t.idx)])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "no debt details before identity verification")])
