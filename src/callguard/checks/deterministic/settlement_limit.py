"""deterministic.settlement_limit (P08). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.settlement_limit")
class SettlementLimitCheck(StubCheck):
    """Stub for deterministic.settlement_limit; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()
