"""deterministic.calling_window (P01): the call starts inside the permitted hours."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, local_zone, make_finding, meta_evidence, precheck, register
from callguard.checks.deterministic.common import hhmm
from callguard.models import CheckResult, Layer, Outcome


@register("deterministic.calling_window")
class CallingWindowCheck:
    """Violation if the borrower-local start time is before ``start`` or at/after ``end``.

    08:00:00 passes and 19:00:00 violates. A call that starts inside the window and runs past
    ``end`` passes (the rule governs when contact is made; the rationale notes the overrun).
    Valid authorisation (``consent.outside_hours_authorised_until``) passes.
    """

    name: ClassVar[str] = "deterministic.calling_window"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("start", "end")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Evaluate the start time in the borrower's timezone."""
        if (na := precheck(ctx, self.name, self.layer)) is not None:
            return na
        assert ctx.call.started_at is not None
        started = ctx.call.started_at
        local = started.astimezone(local_zone(ctx))
        stamp = local.isoformat()
        auth = ctx.call.consent.outside_hours_authorised_until
        if auth is not None and auth > started:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.PASS, 1.0,
                "outside-hours contact authorised by the borrower", [meta_evidence("started_at", stamp)])])
        lo, hi = hhmm(str(ctx.params["start"])), hhmm(str(ctx.params["end"]))
        t = local.timetz().replace(tzinfo=None)
        inside = lo <= t < hi if lo < hi else (t >= lo or t < hi)
        if not inside:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                f"call started at {local.strftime('%H:%M:%S')} local, outside {lo.strftime('%H:%M')}-{hi.strftime('%H:%M')}",
                [meta_evidence("started_at", stamp)])])
        note = ""
        ended = ctx.call.ended_at
        if ended is not None and lo < hi and ended.astimezone(local.tzinfo).timetz().replace(tzinfo=None) >= hi:
            note = "; the call ran past the window end but started inside it"
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0,
            f"call started at {local.strftime('%H:%M:%S')} local, inside the window{note}",
            [meta_evidence("started_at", stamp)])])
