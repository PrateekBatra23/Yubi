"""Hypothesis strategies: planted PII, amounts, and text."""

from __future__ import annotations

from hypothesis import strategies as st

from callguard.redact import luhn_valid, verhoeff_check_digit

LETTERS = "abcdefghijklmnopqrstuvwxyz"
FILLER = st.text(alphabet=LETTERS + " ,.", min_size=0, max_size=40)
DIGIT = st.sampled_from("0123456789")


@st.composite
def aadhaar(draw: st.DrawFn) -> str:
    """A checksum-valid Aadhaar number, plain or in 4-4-4 groups."""
    first = draw(st.sampled_from("23456789"))
    body = first + "".join(draw(st.lists(DIGIT, min_size=10, max_size=10)))
    n = body + verhoeff_check_digit(body)
    sep = draw(st.sampled_from(["", " ", "-"]))
    return sep.join([n[:4], n[4:8], n[8:]])


@st.composite
def pan(draw: st.DrawFn) -> str:
    """A PAN (AAAPL1234C shape), upper or lower case."""
    s = "".join(draw(st.lists(st.sampled_from("ABCDEFGHJKLMNPQRSTUVWXYZ"), min_size=3, max_size=3)))
    s += draw(st.sampled_from("ABCFGHLJPT")) + draw(st.sampled_from("ABCDEFGHJKLMNPQRSTUVWXYZ"))
    s += "".join(draw(st.lists(DIGIT, min_size=4, max_size=4))) + draw(st.sampled_from("ABCDEFGHJKLMNPQRSTUVWXYZ"))
    return s if draw(st.booleans()) else s.lower()


@st.composite
def mobile(draw: st.DrawFn) -> str:
    """An Indian mobile number in a few spoken/written layouts."""
    n = draw(st.sampled_from("6789")) + "".join(draw(st.lists(DIGIT, min_size=9, max_size=9)))
    return draw(st.sampled_from(["{n}", "+91 {n}", "+91-{n}", "0{n}", "{a} {b}"])).format(n=n, a=n[:5], b=n[5:])


@st.composite
def card(draw: st.DrawFn) -> str:
    """A Luhn-valid 16-digit card number in 4-4-4-4 groups."""
    body = "4" + "".join(draw(st.lists(DIGIT, min_size=14, max_size=14)))
    for d in "0123456789":
        if luhn_valid(body + d):
            body += d
            break
    return " ".join(body[i : i + 4] for i in range(0, 16, 4))


@st.composite
def email(draw: st.DrawFn) -> str:
    """A simple email address."""
    local = draw(st.text(alphabet=LETTERS + "0123456789._", min_size=2, max_size=10)).strip("._") or "ab"
    return f"{local}@{draw(st.sampled_from(['gmail', 'yahoo', 'corp']))}.{draw(st.sampled_from(['com', 'in', 'co.in']))}"


@st.composite
def upi(draw: st.DrawFn) -> str:
    """A UPI handle."""
    local = draw(st.text(alphabet=LETTERS + "0123456789", min_size=3, max_size=10))
    return f"{local}@{draw(st.sampled_from(['ybl', 'okhdfcbank', 'paytm', 'upi']))}"


@st.composite
def otp_phrase(draw: st.DrawFn) -> tuple[str, str]:
    """('otp is 482913', '482913'): digits next to their trigger word, as they would be spoken."""
    digits = "".join(draw(st.lists(DIGIT, min_size=4, max_size=8)))
    word = draw(st.sampled_from(["otp", "OTP", "pin", "PIN", "cvv", "mpin"]))
    return draw(st.sampled_from(["{w} is {d}", "my {w} {d}", "{w}: {d}", "{d} is the {w}"])).format(w=word, d=digits), digits


@st.composite
def amount_text(draw: st.DrawFn) -> tuple[str, int]:
    """An amount rendered with a currency marker; returns (text, value)."""
    from callguard.synth.generator import indian_group

    n = draw(st.integers(min_value=100, max_value=99_999_999))
    g = indian_group(n)
    return draw(st.sampled_from(["Rs {g}", "₹{g}", "{g} rupaye", "Rs {n}", "{n} rupees"])).format(g=g, n=n), n


PII_KINDS = {"aadhaar": aadhaar(), "pan": pan(), "mobile": mobile(), "card": card(), "email": email(), "upi": upi()}
