"""PII redaction tests."""

import pytest

from callguard.models import LenderConfig
from callguard.redact import (
    luhn_valid,
    mask_types,
    redact,
    redact_obj,
    verhoeff_check_digit,
    verhoeff_valid,
)

LENDER = LenderConfig(
    name_aliases=["ABC Finance"],
    payment_channels_allowlist={"upi_ids": ["abcfinance@hdfcbank"], "domains": ["pay.abcfinance.in"]},
    contact_allowlist={"phones": ["1600123456"], "emails": ["grievance@abcfinance.in"]},
)


def aadhaar() -> str:
    """A checksum-valid 12-digit number."""
    base = "23456789012"
    return base + verhoeff_check_digit(base)


def test_verhoeff_known_values() -> None:
    """Known Verhoeff vectors: 2363 has check digit 3; flipping a digit breaks it."""
    assert verhoeff_check_digit("236") == "3" and verhoeff_valid("2363") and not verhoeff_valid("2364")
    a = aadhaar()
    assert verhoeff_valid(a) and not verhoeff_valid(a[:-1] + str((int(a[-1]) + 1) % 10))


def test_luhn() -> None:
    """Luhn on a known card number."""
    assert luhn_valid("4111111111111111") and not luhn_valid("4111111111111112")


@pytest.mark.parametrize(
    ("text", "mask"),
    [
        ("number 2345 6789 0128 hai", None),  # replaced below with a valid one
        ("PAN is ABCPD1234E ok", "[PAN]"),
        ("pan abcpd1234e", "[PAN]"),
        ("call me on 9876543210", "[PHONE]"),
        ("call +91 98765 43210", "[PHONE]"),
        ("call 098765-43210", "[PHONE]"),
        ("write to rahul.s@gmail.com", "[EMAIL]"),
        ("pay to rahul12@ybl", "[UPI]"),
        ("my OTP is 482913", "[SECRET]"),
        ("pin 1234 hai", "[SECRET]"),
        ("cvv 123x 4567", None),
        ("ओटीपी ४८२९१३ है", "[SECRET]"),
        ("account number 123456789012", "[ACCOUNT]"),
        ("a/c 123456789 mein", "[ACCOUNT]"),
        ("card 4111 1111 1111 1111", "[CARD]"),
        ("PIN code 400001", "[PINCODE]"),
        ("pincode 400001 hai", "[PINCODE]"),
    ],
)
def test_each_pii_type_is_masked(text: str, mask: str | None) -> None:
    """Every PII type from the spec is masked with its token."""
    if mask is None and "2345" in text:
        text, mask = f"number {aadhaar()} hai", "[AADHAAR]"
    out = redact(text)
    if mask:
        assert mask in out, out
    for digits in ("9876543210", "482913", "4111", "ABCPD1234E", "rahul.s@gmail.com"):
        assert digits not in out or digits == "4111" and "[CARD]" not in out


def test_postal_pin_code_is_not_a_secret() -> None:
    """'PIN code 400001' is a postal code, never [SECRET]."""
    assert redact("registered PIN code 400001") == "registered PIN code [PINCODE]"


def test_invalid_checksums_are_not_masked() -> None:
    """A 12-digit number failing Verhoeff and a 16-digit failing Luhn stay readable."""
    bad_aadhaar = "234567890123" if not verhoeff_valid("234567890123") else "234567890124"
    assert "[AADHAAR]" not in redact(f"id {bad_aadhaar}")
    assert "[CARD]" not in redact("ref 4111111111111112")


def test_money_is_never_masked() -> None:
    """Amounts survive, even a 10-digit one next to a currency marker."""
    for t in ("Rs 12,450", "₹12450.00", "1,24,500 rupaye", "Rs 9876543210 due", "9876543210 rupees",
              "outstanding 12450 rupaye"):
        assert redact(t) == t


def test_lender_allowlist_gets_its_own_masks() -> None:
    """Official contacts and payment IDs are [LENDER_*], not borrower PII."""
    out = redact("call 1600123456, mail grievance@abcfinance.in, pay abcfinance@hdfcbank", lender=LENDER)
    assert out == "call [LENDER_CONTACT], mail [LENDER_CONTACT], pay [LENDER_UPI]"
    assert redact("write other@abcfinance.in", lender=LENDER) == "write [EMAIL]"


def test_borrower_name_masked_exact_case_insensitive() -> None:
    """The known borrower name is masked wherever it appears."""
    assert redact("RAHUL sharma ji se baat", "Rahul Sharma") == "[NAME] ji se baat"
    assert redact("Rahulsharma", "Rahul Sharma") == "Rahulsharma"


def test_overlap_priority_first_wins() -> None:
    """A name span wins over anything inside it."""
    assert redact("9876543210 ne kaha", "9876543210") == "[NAME] ne kaha"


def test_spoken_digits() -> None:
    """Digits spoken as words next to a trigger word are masked."""
    assert redact("otp four eight two nine one three") == "otp [SECRET]"
    assert redact("number nine eight seven six five four three two one zero") == "number [PHONE]"


def test_idempotent_on_masks_and_names() -> None:
    """Re-redacting never changes the output, even when the name equals a mask word."""
    for text, name in [("PAN ABCPD1234E and 9876543210", None), ("hi PAN there", "PAN"), ("x [NAME] y", "name")]:
        once = redact(text, name)
        assert redact(once, name) == once


def test_redact_obj_walks_containers() -> None:
    """Strings inside dicts and lists are redacted."""
    out = redact_obj({"d": "9876543210", "l": ["mail a@b.co", 5], "n": None})
    assert out == {"d": "[PHONE]", "l": ["mail [EMAIL]", 5], "n": None}


def test_mask_types() -> None:
    """mask_types lists the tokens present."""
    assert mask_types(["a [PAN] b", "[PHONE]", "none"]) == {"[PAN]", "[PHONE]"}
