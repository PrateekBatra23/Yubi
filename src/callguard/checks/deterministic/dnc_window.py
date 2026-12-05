"""deterministic.dnc_window (P02): no call inside a borrower's do-not-call window."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from callguard.checks.base import CheckContext, local_zone, make_finding, meta_evidence, precheck, register
from callguard.models import CheckResult, Layer, Outcome, TimeWindow


def in_window(local: datetime, w: TimeWindow) -> bool:
    """True if the local time falls inside ``w`` (a window with end < start wraps past midnight)."""
    t = local.timetz().replace(tzinfo=None)
    wd = local.weekday()
    if w.start < w.end:
        return w.start <= t < w.end and wd in w.days
    if w.start == w.end:
        return False
    if t >= w.start:
        return wd in w.days
    return t < w.end and (wd - 1) % 7 in w.days  # after midnight: belongs to the previous day's window


@register("deterministic.dnc_window")
class DncWindowCheck:
    """Violation if the call starts inside a window in the record's consent metadata or in a
    window stored in state from an earlier call where the customer asked not to be called then.
    """

    name: ClassVar[str] = "deterministic.dnc_window"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: CheckContext) -> CheckResult:
        """Check the local start time against every known window."""
        if (na := precheck(ctx, self.name, self.layer)) is not None:
            return na
        assert ctx.call.started_at is not None
        local = ctx.call.started_at.astimezone(local_zone(ctx))
        sources = [("consent metadata", w) for w in ctx.call.consent.do_not_call_windows]
        sources += [("an earlier call", w) for w in ctx.state.dnc_windows]
        for src, w in sources:
            if in_window(local, w):
                return CheckResult(findings=[make_finding(
                    ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                    f"call started at {local.strftime('%H:%M:%S')}, inside a do-not-call window "
                    f"{w.start.strftime('%H:%M')}-{w.end.strftime('%H:%M')} from {src}",
                    [meta_evidence("started_at", local.isoformat())])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "no do-not-call window covers the start time",
            [meta_evidence("started_at", local.isoformat())])])
