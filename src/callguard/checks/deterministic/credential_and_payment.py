"""deterministic.credential_and_payment (P17). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.credential_and_payment")
class CredentialAndPaymentCheck(StubCheck):
    """Stub for deterministic.credential_and_payment; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('lexicon', 'speaker', 'safe_frames')
