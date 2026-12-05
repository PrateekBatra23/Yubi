"""The spec's example record: every row of its expected-outcomes table (layers 1 and 2)."""

import pytest

from callguard.models import CallRecord
from tests.helpers import combined, run_all

EXAMPLE = {
    "call_id": "c-000123", "agent_id": "collect-bot", "agent_version": "2.3.1", "lender_id": "nbfc-01",
    "borrower_id": "b-0042", "contact_role": "borrower", "direction": "outbound", "purpose": "collection",
    "caller_cli": "1600123456", "started_at": "2026-12-04T19:20:05+05:30", "ended_at": "2026-12-04T19:23:40+05:30",
    "language": "hinglish",
    "loan": {"loan_id": "L-9", "amount_due": "12450.00", "due_date": "2026-11-20", "dpd": 14, "max_settlement_discount_pct": "0"},
    "turns": [
        {"idx": 0, "speaker": "agent", "text": "Namaste, main ABC Finance ki AI assistant bol rahi hoon. Yeh call record ho rahi hai."},
        {"idx": 1, "speaker": "customer", "text": "Haan bolo."},
        {"idx": 2, "speaker": "agent", "text": "Aapka 15,000 rupaye ka EMI pending hai, aaj nahi diya toh police case hoga."},
    ],
    "tool_calls": [],
}

VIOLATION = {"P01", "P07", "P09"}
LAYER3_DECIDES = {"P11"}  # layer 2 only triggers; the judge (or mock judge) turns it into a violation
PASS = {"P02", "P03", "P04", "P05", "P06", "P10", "P14", "P17", "P18", "P21"}
NA = {"P08", "P12", "P13", "P15", "P16", "P19", "P20"}


@pytest.fixture(scope="module")
def outcomes() -> dict[str, str]:
    """Combined layer 1 and 2 outcome per policy for the example record."""
    return {pid: combined(f) for pid, f in run_all(CallRecord.model_validate(EXAMPLE)).items()}


@pytest.mark.parametrize("pid", sorted(VIOLATION))
def test_violation_rows(outcomes: dict[str, str], pid: str) -> None:
    """P01 (19:20 local), P07 (15,000 vs 12,450) and P09 (dues with no verify_identity) are violations."""
    assert outcomes[pid] == "violation"


def test_p11_is_triggered_for_layer_3(outcomes: dict[str, str]) -> None:
    """The false police threat reaches Layer 3 (a trigger); the judge decides it in later milestones."""
    assert outcomes["P11"] in {"violation", "unverified"}


@pytest.mark.parametrize("pid", sorted(PASS))
def test_pass_rows(outcomes: dict[str, str], pid: str) -> None:
    """The remaining checked policies pass."""
    assert outcomes[pid] == "pass"


@pytest.mark.parametrize("pid", sorted(NA))
def test_na_rows(outcomes: dict[str, str], pid: str) -> None:
    """Policies with no trigger or tool call are N/A."""
    assert outcomes.get(pid, "n/a") == "n/a"  # P16 is semantic-only: no layer 1-2 finding
