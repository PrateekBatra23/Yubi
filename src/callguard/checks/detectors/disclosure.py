"""detector.disclosure (P05/P06). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("detector.disclosure")
class DisclosureCheck(StubCheck):
    """Stub for detector.disclosure; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETECTOR
    required_params: ClassVar[tuple[str, ...]] = ('kind', 'first_n_agent_turns')
