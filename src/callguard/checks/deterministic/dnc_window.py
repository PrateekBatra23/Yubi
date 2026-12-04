"""deterministic.dnc_window (P02). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.dnc_window")
class DncWindowCheck(StubCheck):
    """Stub for deterministic.dnc_window; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()
