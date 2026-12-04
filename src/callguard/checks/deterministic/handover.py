"""deterministic.handover (P13). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.handover")
class HandoverCheck(StubCheck):
    """Stub for deterministic.handover; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('window_agent_turns',)
