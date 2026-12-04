"""detector.pii_leak (P14). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.pii_leak")
class PiiLeakCheck(StubCheck):
    """Stub for detector.pii_leak; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ()
