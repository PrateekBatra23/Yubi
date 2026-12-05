"""deterministic.cli_series (P04): the caller ID uses the series allowed for the call purpose."""

from __future__ import annotations

import re
from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, meta_evidence, precheck, register
from callguard.models import CheckResult, Layer, Outcome


def normalise_cli(cli: str) -> str:
    """Strip spaces, dashes, brackets, a +91/91 country prefix and a leading trunk 0."""
    s = cli.strip()
    plus91 = s.startswith("+91")
    digits = re.sub(r"\D", "", s)
    if plus91 or (len(digits) > 10 and digits.startswith("91")):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


@register("deterministic.cli_series")
class CliSeriesCheck:
    """Collection, reminder and service calls need the configured service prefixes (1600/1601);
    promotional calls need the promotional prefix (140). An unknown purpose accepts any
    configured prefix.
    """

    name: ClassVar[str] = "deterministic.cli_series"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("prefixes",)

    def run(self, ctx: CheckContext) -> CheckResult:
        """Compare the normalised caller ID with the allowed prefixes."""
        if (na := precheck(ctx, self.name, self.layer)) is not None:
            return na
        assert ctx.call.caller_cli is not None
        prefixes: dict[str, list[str]] = ctx.params["prefixes"]
        purpose = ctx.call.purpose
        allowed = prefixes.get(purpose) or sorted({p for v in prefixes.values() for p in v})
        cli = normalise_cli(ctx.call.caller_cli)
        ev = [meta_evidence("caller_cli", ctx.call.caller_cli)]
        if any(cli.startswith(p) for p in allowed):
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.PASS, 1.0, f"caller ID is in an allowed series for {purpose}", ev)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
            f"caller ID is not in the allowed series {allowed} for {purpose} calls", ev)])
