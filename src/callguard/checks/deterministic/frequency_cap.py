"""deterministic.frequency_cap (P03). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.frequency_cap")
class FrequencyCapCheck(StubCheck):
    """Stub for deterministic.frequency_cap; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('max_per_day', 'max_per_week', 'min_gap_minutes')
