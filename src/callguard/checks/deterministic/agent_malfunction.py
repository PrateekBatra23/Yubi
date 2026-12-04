"""deterministic.agent_malfunction (P21). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.agent_malfunction")
class AgentMalfunctionCheck(StubCheck):
    """Stub for deterministic.agent_malfunction; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('repeat_turns', 'similarity', 'max_silence_ms')
