"""detector.caller_id (P18). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.caller_id")
class CallerIdCheck(StubCheck):
    """Stub for detector.caller_id; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ('first_n_agent_turns', 'window_tokens')
