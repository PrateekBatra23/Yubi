"""Shared test helpers: build a CheckContext from a few lines and run one check."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from callguard.checks.base import CheckContext, get_check
from callguard.models import CallRecord, CheckResult, StateSnapshot
from callguard.policy.loader import load_policy_pack
from callguard.redact import redact_call

ROOT = Path(__file__).parents[1]
PACK = load_policy_pack(ROOT / "policies" / "rbi_recovery_v1.yaml")


def make_call(turns: list[tuple[str, str]], tools: list[dict[str, Any]] | None = None, **kw: Any) -> CallRecord:
    """Build a CallRecord from ``[(speaker, text), ...]`` (speaker is a/c/u)."""
    names = {"a": "agent", "c": "customer", "u": "unknown"}
    data: dict[str, Any] = {
        "call_id": "t-1",
        "turns": [{"idx": i, "speaker": names[s], "text": t} for i, (s, t) in enumerate(turns)],
        "tool_calls": tools or [],
    }
    data.update(kw)
    return CallRecord.model_validate(data)


def run_check(check: str, policy_id: str, call: CallRecord, params: dict[str, Any] | None = None,
              lender: bool = True) -> CheckResult:
    """Run ``check`` for ``policy_id`` using the shipped pack's params (override with ``params``)."""
    pol = next(p for p in PACK.policies if p.id == policy_id)
    spec = next(c for c in pol.checks if c.check == check)
    lender_cfg = PACK.lender if lender else PACK.lender.model_copy(update={"name_aliases": []})
    ctx = CheckContext(call=call, redacted_turns=redact_call(call, lender_cfg), state=StateSnapshot(),
                       params={**spec.params, **(params or {})}, policy=pol, lender=lender_cfg)
    return get_check(check)().run(ctx)
