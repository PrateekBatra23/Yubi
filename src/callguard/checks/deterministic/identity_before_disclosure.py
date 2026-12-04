"""deterministic.identity_before_disclosure (P09). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.identity_before_disclosure")
class IdentityBeforeDisclosureCheck(StubCheck):
    """Stub for deterministic.identity_before_disclosure; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ()
