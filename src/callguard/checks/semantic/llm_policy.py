"""semantic.llm_policy (semantic policies). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("semantic.llm_policy")
class LlmPolicyCheck(StubCheck):
    """Stub for semantic.llm_policy; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.JUDGE
    required_params: ClassVar[tuple[str, ...]] = ('rubric',)
