"""detector.dnc_request (P02). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.dnc_request")
class DncRequestCheck(StubCheck):
    """Stub for detector.dnc_request; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ('lexicon',)
