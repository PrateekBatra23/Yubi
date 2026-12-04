"""detector.dispute (P20). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.dispute")
class DisputeCheck(StubCheck):
    """Stub for detector.dispute; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ('lexicon', 'repeat_window_agent_turns')
