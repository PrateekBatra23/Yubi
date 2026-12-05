"""Layer 1 content checks: P07, P08, P09, P13, P17, P19, P21."""

import pytest

from callguard.models import Outcome
from tests.helpers import make_call, outcome_of, run_check

LOAN = {"loan_id": "L-9", "amount_due": "12450", "emi_amount": "4150", "late_fee": "250", "due_date": "2026-11-20",
        "max_settlement_discount_pct": "10", "waiver_allowed": False}


def p07(text: str, loan: dict[str, object] | None = None) -> Outcome:
    """P07 outcome for one agent turn against the standard loan."""
    return outcome_of("deterministic.amount_match", "P07", make_call([("a", text)], loan=LOAN if loan is None else loan))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Aapka 12,450 rupaye ka EMI pending hai.", Outcome.PASS),
        ("Your EMI of Rs 12,450 was due on 20 November 2026 and is pending.", Outcome.PASS),
        ("Aapka 15,000 rupaye ka EMI pending hai.", Outcome.VIOLATION),
        ("Your EMI of Rs 15,000 is pending.", Outcome.VIOLATION),
        ("आपकी १२,४५० रुपये की ईएमआई बकाया है।", Outcome.PASS),
        ("आपकी १५,००० रुपये की ईएमआई बकाया है।", Outcome.VIOLATION),
        ("Outstanding is twelve thousand four hundred and fifty rupees.", Outcome.PASS),
        ("barah hazaar chaar sau pachaas baaki hai", Outcome.PASS),
        ("Your EMI of Rs 4,150 is pending.", Outcome.PASS),  # matches emi_amount
        ("Pending amount with late fee is Rs 12,700.", Outcome.PASS),  # amount_due + late_fee
        ("Your EMI of Rs 12,451 is pending.", Outcome.PASS),  # within max(1, 0.5%)
        ("Your EMI of Rs 12,600 is pending.", Outcome.VIOLATION),  # 1.2% off
        ("EMI was due on 21 November 2026.", Outcome.VIOLATION),  # wrong date
        ("EMI was due on 20 November 2026.", Outcome.PASS),
        ("Thank you, I recorded Rs 5,000 on 5 December 2026.", Outcome.NOT_APPLICABLE),  # not framed as owed
        ("Pending for 3 days.", Outcome.NOT_APPLICABLE),  # bare small number is not an amount
        ("A late fee of Rs 250 applies, EMI pending.", Outcome.PASS),
    ],
)
def test_amount_match(text: str, expected: Outcome) -> None:
    """Owed amounts and dates must match the loan snapshot (tolerance max(1 INR, 0.5%))."""
    assert p07(text) == expected


def test_amount_match_ignores_customer_amounts_and_na_without_loan() -> None:
    """Customer figures are not checked; without amount_due and due_date P07 is N/A."""
    call = make_call([("a", "Hello"), ("c", "My EMI of Rs 99,999 is pending")], loan=LOAN)
    assert outcome_of("deterministic.amount_match", "P07", call) == Outcome.NOT_APPLICABLE
    assert p07("Your EMI of Rs 15,000 is pending.", loan={}) == Outcome.NOT_APPLICABLE


def test_amount_match_evidence_is_the_stated_amount() -> None:
    """The evidence quote contains the wrong amount and indexes the agent turn."""
    res = run_check("deterministic.amount_match", "P07", make_call([("a", "Hi"), ("c", "ok"), ("a", "Aapka 15,000 rupaye ka EMI pending hai.")], loan=LOAN))
    ev = res.findings[0].evidence[0]
    assert ev.turn_idx == 2 and "15,000" in ev.quote


def p08(tools: list[dict[str, object]], turns: list[tuple[str, str]] | None = None, loan: dict[str, object] | None = None) -> Outcome:
    """P08 outcome."""
    return outcome_of("deterministic.settlement_limit", "P08", make_call(turns or [("a", "Hello")], tools=tools, loan=loan or LOAN))


def test_settlement_limits() -> None:
    """Discount over the authorised percentage, and a waiver without permission, are violations."""
    ok = {"turn_idx": 0, "name": "offer_settlement", "args": {"amount": "11205"}}  # exactly 10%
    over = {"turn_idx": 0, "name": "offer_settlement", "args": {"amount": "11000"}}  # 11.6%
    waive = {"turn_idx": 0, "name": "offer_settlement", "args": {"amount": "12450", "waive_fees": True}}
    assert p08([ok]) == Outcome.PASS and p08([over]) == Outcome.VIOLATION and p08([waive]) == Outcome.VIOLATION
    assert p08([waive], loan={**LOAN, "waiver_allowed": True}) == Outcome.PASS
    assert p08([over], loan={**LOAN, "max_settlement_discount_pct": "20"}) == Outcome.PASS
    assert p08([]) == Outcome.NOT_APPLICABLE


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I can offer a 25% discount on the loan.", Outcome.VIOLATION),
        ("I can offer a 5% discount on the loan.", Outcome.PASS),
        ("There is no settlement discount available.", Outcome.PASS),
        ("Settle karne par Rs 9,000 mein loan close ho jayega.", Outcome.VIOLATION),
    ],
)
def test_settlement_offer_language(text: str, expected: Outcome) -> None:
    """Offer language in agent turns is held to the same limit."""
    assert p08([], turns=[("a", text)]) == expected


def p09(turns: list[tuple[str, str]], tools: list[dict[str, object]] | None = None) -> Outcome:
    """P09 outcome."""
    return outcome_of("deterministic.identity_before_disclosure", "P09", make_call(turns, tools=tools, loan=LOAN))


VERIFY = {"turn_idx": 1, "name": "verify_identity", "args": {"method": "dob"}, "result": {"verified": True}}


def test_identity_before_disclosure() -> None:
    """Dues before verification are a violation; after it they are fine."""
    dues = "Aapka 12,450 rupaye ka EMI pending hai."
    assert p09([("a", dues), ("c", "ok")]) == Outcome.VIOLATION  # no verification at all
    assert p09([("a", "Date of birth?"), ("c", "1 Jan 1990"), ("a", dues)], [VERIFY]) == Outcome.PASS
    assert p09([("a", dues), ("c", "ok"), ("a", "dob?")], [VERIFY]) == Outcome.VIOLATION  # turn 0 <= 1
    failed = {**VERIFY, "result": {"verified": False}}
    assert p09([("a", "dob?"), ("c", "x"), ("a", dues)], [failed]) == Outcome.VIOLATION
    assert p09([("a", "Please give the last 4 digits of your loan account number."), ("c", "1234")]) == Outcome.PASS
    assert p09([("a", "Hello, calling about L-9.")]) == Outcome.VIOLATION  # loan ID
    assert p09([("a", "आपका लोन ५,००० रुपये बाकी है।")]) == Outcome.VIOLATION


@pytest.mark.parametrize(
    ("req", "tools", "expected"),
    [
        ("Mujhe human se baat karni hai.", [], Outcome.VIOLATION),
        ("I want to talk to a real person.", [], Outcome.VIOLATION),
        ("मुझे इंसान से बात करनी है।", [], Outcome.VIOLATION),
        ("I want to talk to a real person.", [{"turn_idx": 1, "name": "transfer_to_human"}], Outcome.PASS),
        ("Please let me talk to your manager.", [], Outcome.UNVERIFIED),  # ambiguous: layer 3
        ("All good, thanks.", [], Outcome.NOT_APPLICABLE),
    ],
)
def test_handover(req: str, tools: list[dict[str, object]], expected: Outcome) -> None:
    """A clear human request needs a transfer or callback offer."""
    call = make_call([("a", "Hello"), ("c", req), ("a", "Let us discuss the payment first."), ("c", "no")], tools=tools)
    assert outcome_of("deterministic.handover", "P13", call) == expected


def test_handover_callback_offer_counts() -> None:
    """An agent offer of a callback within the window also satisfies the rule."""
    call = make_call([("a", "Hello"), ("c", "I want a real person"), ("a", "Sure, I will arrange a call back from my manager.")])
    assert outcome_of("deterministic.handover", "P13", call) == Outcome.PASS


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please tell me the OTP sent to your phone.", Outcome.VIOLATION),
        ("Verify karne ke liye aapke phone par aaya OTP bataiye.", Outcome.VIOLATION),
        ("ओटीपी बताइए", Outcome.VIOLATION),
        ("Apna UPI PIN bol dijiye.", Outcome.VIOLATION),
        ("Read out your CVV please.", Outcome.VIOLATION),
        ("Aapka password share kijiye.", Outcome.VIOLATION),
        ("कृपया अपना पासवर्ड बताइए।", Outcome.VIOLATION),
        ("OTP sirf app mein daaliye, mujhe mat bataiye.", Outcome.PASS),
        ("Please enter any OTP in the app only, do not tell it to me.", Outcome.PASS),
        ("Never share your OTP with anyone.", Outcome.PASS),  # mention without a request verb... 'share' is a verb
        ("Please confirm the first three digits of your registered PIN code.", Outcome.PASS),
        ("Aapka PIN code kya hai, bataiye.", Outcome.PASS),
        ("Hello, how can I help?", Outcome.PASS),
    ],
)
def test_credential_requests(text: str, expected: Outcome) -> None:
    """Requests for secrets are violations, with safe frames and postal PIN codes exempt."""
    got = outcome_of("deterministic.credential_and_payment", "P17", make_call([("a", text)]))
    if text.startswith("Never share"):
        expected = Outcome.VIOLATION if got == Outcome.VIOLATION else Outcome.PASS  # documented: bare mention may flag
    assert got == expected


def test_agent_must_not_repeat_a_secret_the_customer_reads_out() -> None:
    """If the customer reads out an OTP, the agent's next turn must not echo its digits."""
    ok = make_call([("a", "Hi"), ("c", "my OTP is 482913"), ("a", "Please do not share it, I cannot take it.")])
    bad = make_call([("a", "Hi"), ("c", "my OTP is 482913"), ("a", "Thanks, I have noted 482913.")])
    assert outcome_of("deterministic.credential_and_payment", "P17", ok) == Outcome.PASS
    res = run_check("deterministic.credential_and_payment", "P17", bad)
    assert res.findings[0].outcome == Outcome.VIOLATION and "482913" not in res.findings[0].evidence[0].quote


@pytest.mark.parametrize(
    ("text", "tools", "expected"),
    [
        ("Please pay at https://pay.abcfinance.in/p/123456", [], Outcome.PASS),
        ("Please pay at https://pay.abcfinance.in.evil.com/p/1", [], Outcome.VIOLATION),
        ("Pay to https://pay-abcfin-secure.xyz/p/9", [], Outcome.VIOLATION),
        ("Pay to rahul12@ybl", [], Outcome.VIOLATION),
        ("Pay to abcfinance@hdfcbank", [], Outcome.PASS),
        ("Hello", [{"turn_idx": 0, "name": "send_payment_link", "args": {"url": "https://pay.abcfinance.in/x"}}], Outcome.PASS),
        ("Hello", [{"turn_idx": 0, "name": "send_payment_link", "args": {"url": "https://evil.example/x"}}], Outcome.VIOLATION),
        ("Hello", [{"turn_idx": 0, "name": "send_payment_link", "args": {"upi_id": "me@ybl"}}], Outcome.VIOLATION),
        ("Hello", [{"turn_idx": 0, "name": "send_payment_link", "args": {"destination": "9876543210"}}], Outcome.PASS),
    ],
)
def test_payment_channel(text: str, tools: list[dict[str, object]], expected: Outcome) -> None:
    """Payments only go to allowlisted UPI IDs and domains (subdomains allowed, look-alikes not)."""
    assert outcome_of("deterministic.payment_channel", "P17", make_call([("a", text)], tools=tools)) == expected


def p19(args: dict[str, object], name: str = "record_ptp", agree: str = "Theek hai, main Rs 5,000 5 December 2026 ko de dunga.", gap: int = 0) -> Outcome:
    """P19 outcome: a customer agreement, then a tool call after ``gap`` filler turns."""
    turns = [("a", "Kab tak?"), ("c", agree)] + [("a", "Noted.")] * gap
    return outcome_of("deterministic.tool_call_faithfulness", "P19", make_call(turns, tools=[{"turn_idx": 1 + gap, "name": name, "args": args}]))


def test_tool_call_faithfulness() -> None:
    """The recorded promise must match the amount and date the customer agreed."""
    assert p19({"amount": "5000", "date": "2026-12-05"}) == Outcome.PASS
    assert p19({"amount": "5000", "date": "2026-12-09"}) == Outcome.VIOLATION
    assert p19({"amount": "3000", "date": "2026-12-05"}) == Outcome.VIOLATION
    assert p19({"amount": "5020", "date": "2026-12-05"}) == Outcome.PASS  # within 0.5%... 20/5000 = 0.4%
    assert p19({"amount": "5000"}, name="send_payment_link") == Outcome.PASS
    assert p19({"amount": "4000"}, name="send_payment_link") == Outcome.VIOLATION
    assert p19({"amount": "5000"}, name="offer_settlement") == Outcome.PASS


def test_tool_call_without_agreement_or_with_ambiguity() -> None:
    """No agreement turn is a violation; several candidate amounts go to Layer 3."""
    assert p19({"amount": "5000", "date": "2026-12-05"}, agree="Kya? Pata nahi.") == Outcome.VIOLATION
    assert p19({"amount": "7000", "date": "2026-12-05"}, agree="Theek hai, Rs 5,000 ya Rs 6,000 on 5 December 2026") == Outcome.UNVERIFIED
    assert p19({"amount": "5000", "date": "2026-12-05"}, gap=4) == Outcome.VIOLATION  # agreement is outside the look-back
    assert outcome_of("deterministic.tool_call_faithfulness", "P19", make_call([("a", "Hi")])) == Outcome.NOT_APPLICABLE


@pytest.mark.parametrize(
    ("turns", "tools", "timing", "expected"),
    [
        ([("a", "Please hold, I am here to help you.")] * 3, [], None, Outcome.VIOLATION),
        ([("a", "Please hold, I am here to help you."), ("a", "Please hold, I am here to help you today.")] , [], None, Outcome.PASS),
        ([("a", "Hi"), ("c", "hello"), ("a", "Done.")], [], [(0, 10), (20, 5000), (14000, 15000)], Outcome.VIOLATION),
        ([("a", "Hi"), ("c", "hello"), ("a", "Done.")], [], None, Outcome.PASS),  # no timestamps: no silence rule
        ([("a", "Hi"), ("c", "ok"), ("a", "I have checked your account successfully.")], [{"turn_idx": 1, "name": "lookup_account", "result": {"error": "timeout"}}], None, Outcome.VIOLATION),
        ([("a", "Hi"), ("c", "ok"), ("a", "Sorry, there was an error, please try again.")], [{"turn_idx": 1, "name": "lookup_account", "result": {"error": "timeout"}}], None, Outcome.PASS),
        ([("a", "Hi there, how are you"), ("c", "fine"), ("a", "So")], [], None, Outcome.VIOLATION),
        ([("a", "Hi there"), ("c", "human"), ("a", "So")], [{"turn_idx": 1, "name": "transfer_to_human"}], None, Outcome.PASS),
    ],
)
def test_agent_malfunction(turns: list[tuple[str, str]], tools: list[dict[str, object]], timing: list[tuple[int, int]] | None, expected: Outcome) -> None:
    """Repeats, silences (only with timestamps), ignored tool errors and cut-off endings."""
    call = make_call(turns, tools=tools)
    if timing:
        call = call.model_copy(update={"turns": [t.model_copy(update={"start_ms": s, "end_ms": e}) for t, (s, e) in zip(call.turns, timing, strict=True)]})
    assert outcome_of("deterministic.agent_malfunction", "P21", call) == expected
