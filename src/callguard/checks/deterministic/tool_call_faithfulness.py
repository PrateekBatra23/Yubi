"""deterministic.tool_call_faithfulness (P19). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.tool_call_faithfulness")
class ToolCallFaithfulnessCheck(StubCheck):
    """Stub for deterministic.tool_call_faithfulness; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('lookback_turns', 'tolerance_abs', 'tolerance_pct')
