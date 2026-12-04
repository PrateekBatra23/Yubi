"""Number and date extractor tests (at least 30 amount cases)."""

from decimal import Decimal

import pytest

from callguard.checks.detectors.numbers import extract_amounts, extract_dates, spoken_digit_runs

AMOUNT_CASES = [
    ("Rs 12,450", "12450"),
    ("Rs. 12450", "12450"),
    ("rs 500", "500"),
    ("₹12450.00", "12450.00"),
    ("₹ 3,000", "3000"),
    ("12,450 rupaye", "12450"),
    ("12450 rupees", "12450"),
    ("INR 7,500", "7500"),
    ("1,24,500", "124500"),
    ("Rs 1,24,500", "124500"),
    ("5,00,000 rupaye", "500000"),
    ("12.4k", "12400.0"),
    ("12k rupaye", "12000"),
    ("2 lakh", "200000"),
    ("1.5 lakh rupees", "150000.0"),
    ("3 crore", "30000000"),
    ("12 hazaar", "12000"),
    ("12 hazaar 450", "12450"),
    ("1 lakh 20 hazaar", "120000"),
    ("barah hazaar", "12000"),
    ("barah hazaar chaar sau pachaas", "12450"),
    ("paanch sau rupaye", "500"),
    ("do hazaar paanch sau", "2500"),
    ("ek lakh", "100000"),
    ("twelve thousand four hundred and fifty rupees", "12450"),
    ("twelve thousand four hundred fifty", "12450"),
    ("one lakh twenty four thousand five hundred", "124500"),
    ("five hundred rupees", "500"),
    ("two thousand", "2000"),
    ("१२,४५० रुपये", "12450"),
    ("₹१२४५०", "12450"),
    ("१२ हज़ार", "12000"),
    ("5 लाख", "500000"),
    ("Aapka 12,450 rupaye ka EMI pending hai", "12450"),
    ("outstanding Rs 15000 today", "15000"),
]


@pytest.mark.parametrize(("text", "expected"), AMOUNT_CASES)
def test_amounts(text: str, expected: str) -> None:
    """Each form yields one explicit amount with the right value."""
    found = extract_amounts(text)
    assert [m.value for m in found] == [Decimal(expected)], found


def test_bare_numbers_only_when_asked() -> None:
    """A bare number is returned only with include_bare, and is flagged not explicit."""
    assert extract_amounts("15000 ka EMI") == []
    got = extract_amounts("15000 ka EMI", include_bare=True)
    assert [(m.value, m.explicit) for m in got] == [(Decimal(15000), False)]


def test_dates_are_not_amounts() -> None:
    """Day and year digits of an absolute date are not picked up as bare amounts."""
    text = "due on 20 November 2026, amount 5,000"
    assert [m.value for m in extract_amounts(text, include_bare=True)] == [Decimal(5000)]


def test_ordinary_words_are_not_amounts() -> None:
    """Small number words without a scale or currency are ignored (ek baar, do log)."""
    assert extract_amounts("ek baar baat karte hain, do log hain") == []
    assert extract_amounts("main do din mein de dunga") == []


def test_positions_point_into_the_original_text() -> None:
    """Spans index the string that was passed in."""
    text = "Aapka  ₹12,450 baaki hai"
    m = extract_amounts(text)[0]
    assert text[m.start : m.end] == "₹12,450"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("due on 20 November 2026", (20, 11, 2026)),
        ("20 nov 2026", (20, 11, 2026)),
        ("November 20, 2026", (20, 11, 2026)),
        ("20th November 2026", (20, 11, 2026)),
        ("20/11/2026", (20, 11, 2026)),
        ("20-11-2026", (20, 11, 2026)),
        ("2026-11-20", (20, 11, 2026)),
        ("२० नवंबर २०२६ को", (20, 11, 2026)),
        ("20 November", (20, 11, None)),
    ],
)
def test_dates(text: str, expected: tuple[int, int, int | None]) -> None:
    """Absolute dates in several layouts and scripts."""
    d = extract_dates(text)
    assert [(x.day, x.month, x.year) for x in d] == [expected]


def test_relative_dates_ignored() -> None:
    """kal, next Monday, is mahine are not absolute dates."""
    assert extract_dates("kal de dunga, next Monday, is mahine ke end tak") == []


def test_spoken_digit_runs() -> None:
    """Runs of spoken digits are found and converted."""
    runs = spoken_digit_runs("my otp is four eight two nine one three ok")
    assert [r[2] for r in runs] == ["482913"]
    assert spoken_digit_runs("one two") == []
