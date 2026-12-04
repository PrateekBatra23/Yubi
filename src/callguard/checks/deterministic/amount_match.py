"""deterministic.amount_match (P07). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.amount_match")
class AmountMatchCheck(StubCheck):
    """Stub for deterministic.amount_match; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('tolerance_abs', 'tolerance_pct', 'frame_window_tokens')
