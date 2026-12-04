"""detector.lexicon (P10/P11/P12/P13/P15). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.lexicon")
class LexiconCheck(StubCheck):
    """Stub for detector.lexicon; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ('lexicon', 'emit')
