"""deterministic.payment_channel (P17). Stub: implemented in a later milestone."""

from typing import ClassVar

from callguard.checks.base import StubCheck, register
from callguard.models import Layer


@register("deterministic.payment_channel")
class PaymentChannelCheck(StubCheck):
    """Stub for deterministic.payment_channel; returns N/A until implemented."""

    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ('use_lender_allowlist',)
