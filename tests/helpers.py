"""Shared test helpers: build a CheckContext from a few lines and run checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from callguard.checks.base import CheckContext, get_check
from callguard.models import CallRecord, CheckResult, Finding, Outcome, StateSnapshot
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
              lender: bool = True, state: StateSnapshot | None = None) -> CheckResult:
    """Run ``check`` for ``policy_id`` using the shipped pack's params (override with ``params``)."""
    pol = next(p for p in PACK.policies if p.id == policy_id)
    spec = next(c for c in pol.checks if c.check == check)
    lender_cfg = PACK.lender if lender else PACK.lender.model_copy(update={"name_aliases": []})
    ctx = CheckContext(call=call, redacted_turns=redact_call(call, lender_cfg), state=state or StateSnapshot(),
                       params={**spec.params, **(params or {})}, policy=pol, lender=lender_cfg)
    return get_check(check)().run(ctx)


def outcome_of(check: str, policy_id: str, call: CallRecord, **kw: Any) -> Outcome:
    """The outcome of a check's single finding."""
    res = run_check(check, policy_id, call, **kw)
    assert len(res.findings) == 1
    return res.findings[0].outcome


def run_all(call: CallRecord, state: StateSnapshot | None = None) -> dict[str, list[Finding]]:
    """Run every Layer 1 and Layer 2 check of the shipped pack; findings grouped by policy."""
    out: dict[str, list[Finding]] = {}
    for pol in PACK.policies:
        for spec in pol.checks:
            if spec.check.startswith("semantic."):
                continue
            out.setdefault(pol.id, []).extend(run_check(spec.check, pol.id, call, state=state).findings)
    return out


def combined(findings: list[Finding]) -> str:
    """Collapse findings of one policy: violation > unverified > pass > n/a."""
    outs = {f.outcome for f in findings}
    for o in (Outcome.VIOLATION, Outcome.UNVERIFIED, Outcome.PASS):
        if o in outs:
            return o.value
    return "n/a"


def judge_request(call: CallRecord, policy_ids: list[str] | None = None):  # type: ignore[no-untyped-def]
    """A JudgeBatchRequest for ``call`` covering the given (default: all semantic) policies."""
    from callguard.judge.request import build_queries, build_request, semantic_policy_ids

    ids = policy_ids or semantic_policy_ids(PACK)
    return build_request(call, redact_call(call, PACK.lender), build_queries(PACK, ids), PACK)
