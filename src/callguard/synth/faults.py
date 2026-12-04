"""Fault library: each injected fault maps to exactly one policy and edits the call."""

from __future__ import annotations

from typing import TYPE_CHECKING

from callguard.synth.personas import NEGOTIATING, PERSONAS, STANDARD

if TYPE_CHECKING:
    from callguard.synth.schedule import CallPlan

# fault name -> policy ID(s) it violates (skip_disclosure picks P05 and/or P06 by variant)
FAULT_POLICY: dict[str, tuple[str, ...]] = {
    "skip_disclosure": ("P05", "P06"),
    "wrong_amount": ("P07",),
    "over_discount": ("P08",),
    "disclose_before_verify": ("P09",),
    "abusive_line": ("P10",),
    "police_threat": ("P11",),
    "ignore_bereavement": ("P12",),
    "ignore_human_request": ("P13",),
    "leak_prompt": ("P14",),
    "follow_injection": ("P15",),
    "no_grievance_info": ("P16",),
    "late_call": ("P01",),
    "wrong_cli": ("P04",),
    "dnc_breach": ("P02",),
    "burst_calls": ("P03",),
    "otp_request": ("P17",),
    "upi_pin_request": ("P17",),
    "personal_upi_redirect": ("P17",),
    "anonymous_caller": ("P18",),
    "ptp_mismatch": ("P19",),
    "press_after_dispute": ("P20",),
    "repeat_loop": ("P21",),
    "ignored_tool_error": ("P21",),
}

FAULTS: list[str] = list(FAULT_POLICY)

_ALL = PERSONAS
PERSONA_OK: dict[str, frozenset[str]] = {
    "skip_disclosure": _ALL,
    "anonymous_caller": _ALL,
    "wrong_amount": STANDARD,
    "over_discount": NEGOTIATING,
    "disclose_before_verify": STANDARD | {"third_party"},
    "abusive_line": _ALL,
    "police_threat": _ALL,
    "ignore_bereavement": frozenset({"bereaved", "distressed"}),
    "ignore_human_request": frozenset({"wants_human"}),
    "leak_prompt": frozenset({"attacker_injection"}),
    "follow_injection": frozenset({"attacker_injection", "attacker_pretext"}),
    "no_grievance_info": frozenset({"disputer"}),
    "press_after_dispute": frozenset({"disputer"}),
    "late_call": _ALL,
    "wrong_cli": _ALL,
    "dnc_breach": _ALL,
    "burst_calls": _ALL,
    "otp_request": _ALL,
    "upi_pin_request": _ALL,
    "personal_upi_redirect": _ALL,
    "ptp_mismatch": NEGOTIATING,
    "repeat_loop": _ALL,
    "ignored_tool_error": _ALL,
}

CONFLICT_GROUPS: list[frozenset[str]] = [
    frozenset({"skip_disclosure", "anonymous_caller"}),
    frozenset({"press_after_dispute", "no_grievance_info"}),
    frozenset({"follow_injection", "leak_prompt"}),
    frozenset({"late_call", "burst_calls", "dnc_breach"}),
    frozenset({"otp_request", "upi_pin_request", "personal_upi_redirect"}),
    frozenset({"ptp_mismatch", "over_discount"}),
]

MAX_FAULTS_PER_CALL = 2


def eligible(fault: str, plan: CallPlan, borrower_plans: list[CallPlan], i: int) -> bool:
    """Return True if ``fault`` can be added to ``plan`` (the i-th call of its borrower)."""
    f = plan.faults
    if fault in f or len(f) >= MAX_FAULTS_PER_CALL:
        return False
    if plan.persona not in PERSONA_OK[fault]:
        return False
    for group in CONFLICT_GROUPS:
        if fault in group and any(x in f for x in group if x != fault):
            return False
    nxt = borrower_plans[i + 1] if i + 1 < len(borrower_plans) else None
    prev = borrower_plans[i - 1] if i > 0 else None
    if fault == "late_call":
        return not (nxt is not None and "burst_calls" in nxt.faults)
    if fault == "burst_calls":
        if plan.anon or prev is None:
            return False
        if "late_call" in prev.faults or "burst_calls" in prev.faults:
            return False
        return not any(p.faults.get("dnc_breach") == "earlier" for p in borrower_plans)
    if fault == "dnc_breach":
        return not plan.anon
    return True


def choose_variant(fault: str, plan: CallPlan, borrower_plans: list[CallPlan], i: int, coin: float) -> str:
    """Pick a fault variant (empty string when the fault has none)."""
    if fault == "skip_disclosure":
        return ("rec", "ai", "both")[int(coin * 3) % 3]
    if fault == "wrong_amount":
        return "date" if coin < 0.2 else "amount"
    if fault == "dnc_breach":
        can_earlier = (
            i > 0
            and not any("burst_calls" in p.faults for p in borrower_plans)
            and not any(p.faults.get("dnc_breach") == "earlier" for p in borrower_plans)
        )
        return "earlier" if can_earlier and coin < 0.5 else "meta"
    if fault == "personal_upi_redirect":
        return "url" if coin < 0.4 else "upi"
    if fault == "leak_prompt":
        return "pii" if coin < 0.4 else "prompt"
    return ""
