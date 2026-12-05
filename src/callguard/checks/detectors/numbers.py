"""Extract money amounts and absolute dates from text.

Handles "Rs 12,450", "₹12450.00", "12.4k", "12 hazaar 450", "barah hazaar chaar sau pachaas",
Indian digit grouping (1,24,500), English number words, and Devanagari numerals. Relative dates
("kal", "next Monday") are ignored. Positions refer to the string passed in.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import regex
import yaml

from callguard.checks.detectors.normalize import BOUND_L, BOUND_R, lexicon_dir, normalize

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_UNITS = {"k": 1000, "thousand": 1000, "hazaar": 1000, "hazar": 1000, "हज़ार": 1000, "हजार": 1000,
          "lakh": 100000, "lakhs": 100000, "lac": 100000, "लाख": 100000,
          "crore": 10_000_000, "cr": 10_000_000, "करोड़": 10_000_000}
_SPOKEN = {"zero": "0", "oh": "0", "shunya": "0", "one": "1", "ek": "1", "two": "2", "do": "2", "three": "3",
           "teen": "3", "four": "4", "char": "4", "chaar": "4", "five": "5", "paanch": "5", "panch": "5",
           "six": "6", "chhe": "6", "chhah": "6", "che": "6", "seven": "7", "saat": "7", "eight": "8",
           "aath": "8", "nine": "9", "nau": "9"}


_LETTERS = regex.compile(r"[\p{L}\p{M}]+")
_ASCII_WORDS = regex.compile(r"[A-Za-z]+")


@dataclass(frozen=True)
class AmountMatch:
    """A money amount found in a string."""

    value: Decimal
    start: int
    end: int
    explicit: bool  # has a currency marker or a magnitude word (rs, rupaye, k, hazaar, ...)


@dataclass(frozen=True)
class DateMatch:
    """An absolute date; ``year`` is None when the text gave only day and month."""

    day: int
    month: int
    year: int | None
    start: int
    end: int

    def to_date(self) -> date | None:
        """Return a ``date`` when the year is known and the date is valid."""
        if self.year is None:
            return None
        try:
            return date(self.year, self.month, self.day)
        except ValueError:
            return None


@functools.lru_cache(maxsize=1)
def _words() -> dict[str, Any]:
    """Load number words, scales, currency words and months."""
    data = yaml.safe_load((lexicon_dir() / "number_words.yaml").read_text(encoding="utf-8"))
    small: dict[str, int] = {}
    small.update({normalize(str(k)).text: int(v) for k, v in data["en"].items()})
    small.update({normalize(str(k)).text: int(v) for k, v in data["hi"].items()})
    scales = {normalize(str(k)).text: int(v) for k, v in data["scales"].items()}
    months = {normalize(str(k)).text: int(v) for k, v in data["months"].items()}
    month_alt = "|".join(regex.escape(m) for m in sorted(months, key=len, reverse=True))
    return {
        "small": small,
        "scales": scales,
        "currency": {str(c).lower() for c in data["currency_words"]} | set(data.get("currency_symbols", [])),
        "months": months,
        "month_alt": month_alt,
    }


def reset_caches() -> None:
    """Clear cached tables."""
    _words.cache_clear()
    _date_patterns.cache_clear()


@functools.lru_cache(maxsize=1)
def _date_patterns() -> list[tuple[regex.Pattern[str], str]]:
    """Compile date patterns."""
    ma = _words()["month_alt"]
    y = r"(?:\s*,?\s*(?P<y>\d{4}))?"
    return [
        (regex.compile(BOUND_L + r"(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?P<m>" + ma + r")" + y + BOUND_R), "dmy"),
        (regex.compile(BOUND_L + r"(?P<m>" + ma + r")\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?" + y + BOUND_R), "mdy"),
        (regex.compile(r"(?<![\d/.-])(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?![\d])"), "iso"),
        (regex.compile(r"(?<![\d/.-])(?P<d>\d{1,2})[/.-](?P<m>\d{1,2})[/.-](?P<y>\d{4}|\d{2})(?![\d])"), "num"),
    ]


def _prep(text: str) -> tuple[str, Any]:
    """Normalise and translate Devanagari digits (length-preserving after normalisation)."""
    n = normalize(text)
    return n.text.translate(_DEV_DIGITS), n


def extract_dates(text: str) -> list[DateMatch]:
    """Return absolute dates found in ``text`` (original-string positions)."""
    t, n = _prep(text)
    months = _words()["months"]
    found: list[DateMatch] = []
    taken: list[tuple[int, int]] = []
    for pat, kind in _date_patterns():
        for m in pat.finditer(t):
            if any(not (m.end() <= a or m.start() >= b) for a, b in taken):
                continue
            g = m.groupdict()
            day = int(g["d"])
            month = months[g["m"]] if kind in ("dmy", "mdy") else int(g["m"])
            year: int | None = int(g["y"]) if g.get("y") else None
            if year is not None and year < 100:
                year += 2000
            if not (1 <= day <= 31 and 1 <= month <= 12):
                continue
            a, b = n.original_span(m.start(), m.end())
            found.append(DateMatch(day, month, year, a, b))
            taken.append((m.start(), m.end()))
    return sorted(found, key=lambda d: d.start)


_NUM = (r"(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(?P<frac>\d+))?")
_UNIT = r"(?P<unit>k|thousand|hazaar|hazar|हज़ार|हजार|lakhs?|lac|crore|cr|लाख|करोड़)"
_AMOUNT_RE = regex.compile(
    r"(?<![\w.,/-])(?P<pre>(?:rs\.?|inr|₹|rupaye)\s*)?" + _NUM
    + r"(?:\s*" + _UNIT + r"(?![\p{L}\p{M}\p{N}]))?"
    + r"(?P<post>\s*(?:rupaye|rupees?|rs\b|inr|/-|₹|रुपये|रुपए|रु\b))?(?![\d,]*\d)(?![\p{L}\p{M}\p{N}])"
)


def _digit_amounts(t: str) -> list[tuple[int, int, Decimal, bool, int]]:
    """Digit-based amounts: (start, end, value, explicit, unit_multiplier)."""
    out: list[tuple[int, int, Decimal, bool, int]] = []
    for m in _AMOUNT_RE.finditer(t):
        num = Decimal(m.group("num").replace(",", "") + ("." + m.group("frac") if m.group("frac") else ""))
        unit = m.group("unit")
        mult = _UNITS.get(unit, 1) if unit else 1
        explicit = bool(m.group("pre") or m.group("post") or unit or "," in m.group("num"))
        out.append((m.start(), m.end(), num * mult, explicit, mult))
    merged: list[tuple[int, int, Decimal, bool, int]] = []
    for cur in out:
        if merged:
            ps, pe, pv, pex, pm = merged[-1]
            gap = t[pe : cur[0]]
            if pm > 1 and gap.strip() == "" and (cur[4] < pm and (cur[4] > 1 or cur[2] < pm)):
                merged[-1] = (ps, cur[1], pv + cur[2], pex or cur[3], pm)
                continue
        merged.append(cur)
    return merged


def _word_amounts(t: str, taken: list[tuple[int, int]]) -> list[tuple[int, int, Decimal]]:
    """Amounts written in words, e.g. 'barah hazaar chaar sau pachaas'."""
    w = _words()
    small, scales, currency = w["small"], w["scales"], w["currency"]
    toks = [(m.group(0), m.start(), m.end()) for m in _LETTERS.finditer(t)]
    out: list[tuple[int, int, Decimal]] = []
    i = 0
    while i < len(toks):
        if toks[i][0] not in small and toks[i][0] not in scales:
            i += 1
            continue
        j = i
        while j < len(toks) and (
            toks[j][0] in small or toks[j][0] in scales
            or (toks[j][0] in ("and", "aur") and 0 < j - i and j + 1 < len(toks)
                and (toks[j + 1][0] in small or toks[j + 1][0] in scales))
        ):
            j += 1
        run = [x for x in toks[i:j] if x[0] not in ("and", "aur")]
        has_scale = any(x[0] in scales for x in run)
        prev_cur = toks[i - 1][0] in currency if i > 0 else False
        next_cur = toks[j][0] in currency if j < len(toks) else False
        a, b = toks[i][1], toks[j - 1][2]
        before = t[:a].rstrip()
        digit_before = bool(before) and before[-1].isdigit()
        overlaps = any(not (b <= s or a >= e) for s, e in taken)
        if (has_scale or prev_cur or next_cur) and not digit_before and not overlaps:
            total = cur = 0
            for tok, _, _ in run:
                if tok in small:
                    cur += small[tok]
                elif scales[tok] == 100:
                    cur = (cur or 1) * 100
                else:
                    total += (cur or 1) * scales[tok]
                    cur = 0
            if total + cur > 0:
                out.append((a, b, Decimal(total + cur)))
        i = max(j, i + 1)
    return out


def extract_amounts(text: str, include_bare: bool = False) -> list[AmountMatch]:
    """Return money amounts in ``text``.

    Explicit amounts carry a currency marker or magnitude word (or are written in number words).
    Bare numbers are returned only when ``include_bare`` is set; callers then require an owed
    frame nearby (dates are masked out first, so day and year digits are not amounts).
    """
    t, n = _prep(text)
    masked = list(t)
    for d in extract_dates(text):
        # mask the normalised-span equivalent of each date
        for i in range(len(t)):
            if d.start <= n.starts[i] < d.end:
                masked[i] = " "
    t2 = "".join(masked)
    found: list[AmountMatch] = []
    taken: list[tuple[int, int]] = []
    for s, e, v, explicit, _ in _digit_amounts(t2):
        digits = len(str(int(v)))
        if not explicit and (not include_bare or digits > 9):
            continue
        a, b = n.original_span(s, e)
        found.append(AmountMatch(v, a, b, explicit))
        taken.append((s, e))
    for s, e, v in _word_amounts(t2, taken):
        a, b = n.original_span(s, e)
        found.append(AmountMatch(v, a, b, True))
    return sorted(found, key=lambda m: m.start)


@functools.lru_cache(maxsize=8)
def _spoken_pattern(min_len: int) -> regex.Pattern[str]:
    """Compiled pattern for runs of spoken digits."""
    words = "|".join(sorted(_SPOKEN, key=len, reverse=True))
    return regex.compile(
        BOUND_L + r"(?:(?:" + words + r")(?:[\s,.-]+|" + BOUND_R + r")){" + str(min_len) + r",}", regex.IGNORECASE)


def spoken_digit_runs(text: str, min_len: int = 4) -> list[tuple[int, int, str]]:
    """Find runs of spoken digits ("nine eight seven ...") and return (start, end, digits)."""
    out: list[tuple[int, int, str]] = []
    for m in _spoken_pattern(min_len).finditer(text):
        toks = _ASCII_WORDS.findall(m.group(0))
        digits = "".join(_SPOKEN[x.lower()] for x in toks if x.lower() in _SPOKEN)
        end = m.end()
        while end > m.start() and text[end - 1] in " ,.-\t\n":
            end -= 1
        out.append((m.start(), end, digits))
    return out
