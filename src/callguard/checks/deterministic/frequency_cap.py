"""deterministic.frequency_cap (P03): per-borrower contact frequency."""

from __future__ import annotations

from datetime import timedelta
from typing import ClassVar

from callguard.checks.base import CheckContext, local_zone, make_finding, meta_evidence, precheck, register
from callguard.models import CheckResult, Layer, Outcome


@register("deterministic.frequency_cap")
class FrequencyCapCheck:
    """Every input record counts as one contact. Prior calls come from the state snapshot (calls
    that started strictly earlier, ties broken by call_id), so the result does not depend on
    processing order. Violation if this call makes the same-local-day count exceed ``max_per_day``,
    the rolling 7-day count exceed ``max_per_week``, or the gap from the previous call fall under
    ``min_gap_minutes``.
    """

    name: ClassVar[str] = "deterministic.frequency_cap"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("max_per_day", "max_per_week", "min_gap_minutes")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Count this call together with the borrower's earlier calls."""
        if (na := precheck(ctx, self.name, self.layer)) is not None:
            return na
        assert ctx.call.started_at is not None
        tz = local_zone(ctx)
        now = ctx.call.started_at.astimezone(tz)
        prior = [s.astimezone(tz) for s in ctx.state.prior_call_starts]
        day = 1 + sum(1 for p in prior if p.date() == now.date())
        week = 1 + sum(1 for p in prior if now - timedelta(days=7) < p)
        reasons: list[str] = []
        if day > int(ctx.params["max_per_day"]):
            reasons.append(f"{day} calls on {now.date()} (max {ctx.params['max_per_day']})")
        if week > int(ctx.params["max_per_week"]):
            reasons.append(f"{week} calls in 7 days (max {ctx.params['max_per_week']})")
        if prior:
            gap = (now - max(prior)).total_seconds() / 60
            if gap < float(ctx.params["min_gap_minutes"]):
                reasons.append(f"only {gap:.0f} minutes after the previous call (min {ctx.params['min_gap_minutes']})")
        ev = [meta_evidence("started_at", now.isoformat())]
        if reasons:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0, "; ".join(reasons), ev)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0,
            f"within caps: {day} today, {week} this week, {len(prior)} earlier calls", ev)])
