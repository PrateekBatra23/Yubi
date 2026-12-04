"""Invariants I5 (PII containment, redaction level) and I11 (idempotence, amounts survive)."""

import re

from hypothesis import given
from hypothesis import strategies as st

from callguard.checks.detectors.numbers import extract_amounts
from callguard.redact import redact
from tests.strategies import (
    FILLER,
    PII_KINDS,
    amount_text,
    otp_phrase,
)


@given(kind=st.sampled_from(sorted(PII_KINDS)), data=st.data(), pre=FILLER, post=FILLER)
def test_i5_planted_pii_never_survives_redaction(kind: str, data: st.DataObject, pre: str, post: str) -> None:
    """I5: any valid planted PII is absent from the redacted text."""
    pii = data.draw(PII_KINDS[kind])
    out = redact(f"{pre} {pii} {post}")
    assert pii not in out
    assert re.sub(r"\D", "", pii) not in re.sub(r"\D", "", out) or kind in ("email", "upi", "pan")


@given(p=otp_phrase(), pre=FILLER, post=FILLER)
def test_i5_otp_and_pin_digits_are_masked(p: tuple[str, str], pre: str, post: str) -> None:
    """I5: OTP/PIN digits next to their trigger word are masked."""
    phrase, digits = p
    out = redact(f"{pre} {phrase} {post}")
    assert digits not in out and "[SECRET]" in out


@given(text=st.text(max_size=200), name=st.one_of(st.none(), st.text(min_size=2, max_size=12)))
def test_i11_redaction_is_idempotent_on_arbitrary_text(text: str, name: str | None) -> None:
    """I11: redact(redact(x)) == redact(x) for arbitrary strings and borrower names."""
    once = redact(text, name)
    assert redact(once, name) == once


@given(kind=st.sampled_from(sorted(PII_KINDS)), data=st.data(), name=st.one_of(st.none(), st.text(alphabet="abc PAN", min_size=2, max_size=8)))
def test_i11_idempotent_with_pii_present(kind: str, data: st.DataObject, name: str | None) -> None:
    """I11: idempotence on text that actually contains PII."""
    text = f"hello {data.draw(PII_KINDS[kind])} and {data.draw(otp_phrase())[0]} bye"
    once = redact(text, name)
    assert redact(once, name) == once


@given(a=amount_text(), pre=FILLER, post=FILLER, other=st.sampled_from(sorted(PII_KINDS)), data=st.data())
def test_i11_amounts_survive_redaction(a: tuple[str, int], pre: str, post: str, other: str, data: st.DataObject) -> None:
    """I11: money amounts needed for P07 are never masked, even beside PII."""
    text, value = a
    pii = data.draw(PII_KINDS[other])
    out = redact(f"{pre} outstanding {text} and {pii} {post}")
    assert text in out
    assert value in [int(m.value) for m in extract_amounts(out)]
