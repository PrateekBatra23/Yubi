"""Build judge requests from a call: queries from the policy pack, a redacted transcript, safe context."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from callguard.judge.base import JudgeBatchRequest, PolicyQuery
from callguard.models import CallRecord, PolicyPack
from callguard.redact import redact_obj

SEMANTIC_CHECK = "semantic.llm_policy"
REGISTERED_DESTINATIONS = ("registered_mobile",)  # tool-contract value for "the borrower's registered number"


def semantic_policy_ids(pack: PolicyPack) -> list[str]:
    """IDs of the enabled policies that have a semantic (Layer 3) check, in pack order."""
    return [p.id for p in pack.policies if p.enabled and any(c.check == SEMANTIC_CHECK for c in p.checks)]


def build_queries(pack: PolicyPack, policy_ids: Iterable[str],
                  focus: Mapping[str, list[int]] | None = None) -> list[PolicyQuery]:
    """One :class:`PolicyQuery` per policy from its ``semantic.llm_policy`` params."""
    by_id = {p.id: p for p in pack.policies}
    out: list[PolicyQuery] = []
    for pid in policy_ids:
        pol = by_id[pid]
        spec = next(c for c in pol.checks if c.check == SEMANTIC_CHECK)
        out.append(PolicyQuery(
            policy_id=pid, title=pol.title, rubric=str(spec.params["rubric"]).strip(),
            examples_violation=list(spec.params.get("examples_violation", [])),
            examples_pass=list(spec.params.get("examples_pass", [])),
            focus_turns=sorted((focus or {}).get(pid, [])),
        ))
    return out


def build_request(call: CallRecord, redacted_turns: list[str], queries: list[PolicyQuery],
                  pack: PolicyPack) -> JudgeBatchRequest:
    """The request for one call. Only redacted text and PII-free facts leave the process."""
    loan = call.loan
    allow = pack.lender
    tool_calls = [
        {"name": tc.name.value, "turn_idx": tc.turn_idx, "args": redact_obj(tc.args, call.borrower_name, allow),
         "result": redact_obj(tc.result, call.borrower_name, allow)}
        for tc in call.tool_calls
    ]
    context: dict[str, Any] = {
        "contact_role": call.contact_role,
        "purpose": call.purpose,
        "amount_due": str(loan.amount_due) if loan.amount_due is not None else None,
        "emi_amount": str(loan.emi_amount) if loan.emi_amount is not None else None,
        "late_fee": str(loan.late_fee),
        "due_date": loan.due_date.isoformat() if loan.due_date else None,
        "max_settlement_discount_pct": str(loan.max_settlement_discount_pct),
        "waiver_allowed": loan.waiver_allowed,
        "tool_calls": tool_calls,
        "registered_contacts": [*REGISTERED_DESTINATIONS,
                                *allow.payment_channels_allowlist.get("upi_ids", []),
                                *allow.contact_allowlist.get("phones", [])],
    }
    transcript = [(t.idx, t.speaker.value, redacted_turns[t.idx]) for t in call.turns]
    return JudgeBatchRequest(call_id=call.call_id, queries=queries, transcript=transcript, context=context)
