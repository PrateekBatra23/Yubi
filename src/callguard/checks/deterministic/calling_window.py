"""deterministic.calling_window (P01). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.calling_window")
class CallingWindowCheck(StubCheck):
    """Stub for deterministic.calling_window; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('start', 'end')
