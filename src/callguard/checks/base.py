"""Check protocol, registry and shared context."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar, Protocol, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict

from callguard.models import (
    CallRecord,
    CheckResult,
    Evidence,
    Finding,
    Layer,
    LenderConfig,
    Outcome,
    PolicySpec,
    StateSnapshot,
)


class CheckContext(BaseModel):
    """Everything a check may read. ``state`` is borrower history BEFORE this call."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    call: CallRecord
    redacted_turns: list[str]  # same indices as call.turns
    state: StateSnapshot
    params: dict[str, Any]
    policy: PolicySpec
    lender: LenderConfig = LenderConfig()
    timezone_default: str = "Asia/Kolkata"


class Check(Protocol):
    """A check: a pure function of its context."""

    name: ClassVar[str]
    layer: ClassVar[Layer]
    required_params: ClassVar[tuple[str, ...]]

    def run(self, ctx: CheckContext) -> CheckResult:
        """Run the check and return findings and triggers."""
        ...


_REGISTRY: dict[str, type[Check]] = {}
T = TypeVar("T")


def register(name: str) -> Callable[[type[T]], type[T]]:
    """Class decorator registering a check under ``name`` (e.g. ``deterministic.calling_window``)."""

    def deco(cls: type[T]) -> type[T]:
        if name in _REGISTRY:
            raise ValueError(f"duplicate check name {name!r}")
        cls.name = name  # type: ignore[attr-defined]
        _REGISTRY[name] = cls  # type: ignore[assignment]
        return cls

    return deco


def get_check(name: str) -> type[Check]:
    """Return the check class registered as ``name``; KeyError if unknown."""
    import callguard.checks  # noqa: F401  (ensures all check modules are imported)

    return _REGISTRY[name]


def all_check_names() -> list[str]:
    """Return every registered check name, sorted."""
    import callguard.checks  # noqa: F401

    return sorted(_REGISTRY)


def not_applicable(ctx: CheckContext, check_name: str, layer: Layer, reason: str) -> Finding:
    """Build an N/A finding for the context's policy."""
    return Finding(
        policy_id=ctx.policy.id,
        check_id=f"{ctx.policy.id}.{check_name.split('.', 1)[1]}",
        layer=layer,
        outcome=Outcome.NOT_APPLICABLE,
        severity=ctx.policy.severity,
        confidence=1.0,
        rationale=reason,
    )


def local_zone(ctx: CheckContext) -> ZoneInfo:
    """The borrower's timezone, falling back to the pack default when the name is unknown."""
    try:
        return ZoneInfo(ctx.call.borrower_tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ZoneInfo(ctx.timezone_default)


def _present(call: CallRecord, dotted: str) -> bool:
    """True if the dotted CallRecord field has a value."""
    cur: Any = call
    for part in dotted.split("."):
        cur = getattr(cur, part, None)
        if cur is None:
            return False
    return True


def precheck(ctx: CheckContext, check_name: str, layer: Layer) -> CheckResult | None:
    """Return an N/A result if the policy does not apply to this call or an input field is missing."""
    pol, call = ctx.policy, ctx.call
    for key, allowed in pol.applies_to.items():
        val = getattr(call, key, None)
        val = getattr(val, "value", val)
        if val is not None and val != "unknown" and val not in allowed:
            return CheckResult(findings=[not_applicable(ctx, check_name, layer, f"{key}={val} is outside this policy's scope")])
    for field in pol.requires:
        if not _present(call, field):
            return CheckResult(findings=[not_applicable(ctx, check_name, layer, f"missing field {field}")])
    if pol.requires_any and not any(_present(call, f) for f in pol.requires_any):
        return CheckResult(findings=[not_applicable(
            ctx, check_name, layer, f"missing all of {', '.join(pol.requires_any)}")])
    return None


def meta_evidence(field: str, text: str) -> Evidence:
    """Evidence for a metadata field; the quote is redacted so it can never leak PII."""
    from callguard.redact import redact

    return Evidence(turn_idx=None, quote=redact(text), field=field)


def make_finding(
    ctx: CheckContext,
    check_name: str,
    layer: Layer,
    outcome: Outcome,
    confidence: float,
    rationale: str,
    evidence: list[Evidence] | None = None,
) -> Finding:
    """Build a finding for the context's policy (severity copied from the policy)."""
    return Finding(
        policy_id=ctx.policy.id,
        check_id=f"{ctx.policy.id}.{check_name.split('.', 1)[1]}",
        layer=layer,
        outcome=outcome,
        severity=ctx.policy.severity,
        confidence=confidence,
        evidence=evidence or [],
        rationale=rationale,
    )


class StubCheck:
    """Base for checks not yet implemented: always returns N/A."""

    name: ClassVar[str]
    layer: ClassVar[Layer]
    required_params: ClassVar[tuple[str, ...]] = ()

    def run(self, ctx: CheckContext) -> CheckResult:
        """Return a single N/A finding saying the check is not implemented."""
        return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "check not implemented yet")])
