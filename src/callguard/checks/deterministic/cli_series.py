"""deterministic.cli_series (P04). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.cli_series")
class CliSeriesCheck(StubCheck):
    """Stub for deterministic.cli_series; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('prefixes',)
