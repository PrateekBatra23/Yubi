"""PII redaction: mask PII in every string before it is logged, stored, reported or sent to an LLM.

Overlapping spans are resolved first-match-wins in this order: known borrower name, lender
allowlist, Aadhaar, card, PAN, UPI, email, phone, PIN code (postal), OTP/PIN, bank account.
Redaction is idempotent, and money amounts are never masked (a number next to a currency symbol
or the words rupees/rupaye/Rs is left alone).
"""

from __future__ import annotations

import bisect
import functools
from collections.abc import Iterable
from typing import Any

import regex

from callguard.checks.detectors.numbers import spoken_digit_runs
from callguard.models import CallRecord, LenderConfig

_DEV = str.maketrans("०१२३४५६७८९", "0123456789")
_MASK_RE = regex.compile(
    r"\[(?:AADHAAR|PAN|PHONE|EMAIL|ACCOUNT|CARD|UPI|SECRET|PINCODE|NAME|LENDER_CONTACT|LENDER_UPI)\]"
)

# Verhoeff tables
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_valid(number: str) -> bool:
    """Return True if ``number`` (digits) passes the Verhoeff checksum."""
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(number: str) -> str:
    """Return the Verhoeff check digit to append to ``number``."""
    inv = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(inv[c])


def luhn_valid(number: str) -> bool:
    """Return True if ``number`` (digits) passes the Luhn checksum."""
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


_AADHAAR = regex.compile(r"(?<!\d[ -]?)([2-9]\d{3})[ -]?(\d{4})[ -]?(\d{4})(?![ -]?\d)")
_CARD = regex.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PAN = regex.compile(r"(?<![A-Za-z0-9])[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z](?![A-Za-z0-9])", regex.IGNORECASE)
_UPI = regex.compile(r"(?<![\w.@-])[\w.\-]{2,}@[A-Za-z][A-Za-z0-9]+(?![\w@])(?!\.[A-Za-z])")
_EMAIL = regex.compile(r"(?<![\w.@-])[\w.%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?![\w@])")
_PHONE = regex.compile(r"(?<!\d)(?:(?:\+?91|0)[ -]?)?([6-9](?:[ -]?\d){9})(?!\d)")
_PINCODE = regex.compile(
    r"(?:pin\s*code|pincode|पिन\s*कोड|पिनकोड)\W{0,3}(?P<d>\d{6})(?!\d)", regex.IGNORECASE
)
_DIGITS = regex.compile(r"(?<!\d)\d(?:[ -]?\d){3,17}(?!\d)")
_SECRET_WORDS = regex.compile(
    r"(?<![\p{L}\p{M}\p{N}])(?:otp|mpin|pin|cvv|passcode|password|ओटीपी|पिन|सीवीवी|पासवर्ड)(?![\p{L}\p{M}\p{N}])",
    regex.IGNORECASE,
)
_ACCOUNT_WORDS = regex.compile(
    r"(?<![\p{L}\p{M}\p{N}])(?:account|a/c|acct|khata|खाता|अकाउंट)(?![\p{L}\p{M}\p{N}])", regex.IGNORECASE
)
_MONEY_BEFORE = regex.compile(r"(?:rs\.?|inr|₹|rupees?|रु\.?)\s*$", regex.IGNORECASE)
_MONEY_AFTER = regex.compile(r"^\s*(?:rupees?|rupaye|rs\b|inr|रुपये|रुपए|/-)", regex.IGNORECASE)
WORD_WINDOW = 5

Cand = tuple[int, int, int, str]  # priority, start, end, mask


def _is_money(s: str, a: int, b: int) -> bool:
    """True if the span sits next to a currency marker."""
    return bool(_MONEY_BEFORE.search(s[max(0, a - 8) : a]) or _MONEY_AFTER.match(s[b : b + 12]))


def _near(words: list[Any], tok_starts: list[int], a: int, b: int, pat: regex.Pattern[str], s: str) -> bool:
    """True if a token matching ``pat`` is within WORD_WINDOW tokens of the span [a, b)."""
    i = bisect.bisect_right(tok_starts, a) - 1
    j = bisect.bisect_right(tok_starts, b - 1) - 1
    lo, hi = max(0, i - WORD_WINDOW), min(len(words), j + WORD_WINDOW + 1)
    return any(pat.search(w.group(0)) for k, w in enumerate(words[lo:hi], lo) if k < i or k > j)


_NON_DIGIT = regex.compile(r"\D")
_NONSPACE = regex.compile(r"\S+")


def _digits_only(x: str) -> str:
    return str(_NON_DIGIT.sub("", x))


@functools.lru_cache(maxsize=1024)
def _name_pattern(name: str) -> regex.Pattern[str]:
    """Compiled, cached pattern for a known borrower name."""
    parts = [regex.escape(p) for p in name.split()]
    return regex.compile(
        r"(?<![\p{L}\p{M}\p{N}])" + r"\s+".join(parts) + r"(?![\p{L}\p{M}\p{N}])", regex.IGNORECASE)


@functools.lru_cache(maxsize=64)
def _lender_patterns(phones: tuple[str, ...], emails: tuple[str, ...], upis: tuple[str, ...]
                     ) -> tuple[tuple[regex.Pattern[str], str, bool], ...]:
    """Compiled allowlist patterns: (pattern, mask, matches the digit-translated text)."""
    out: list[tuple[regex.Pattern[str], str, bool]] = []
    for phone in phones:
        d = _digits_only(phone)
        if d:
            out.append((regex.compile(r"(?<!\d)(?:\+?91[ -]?)?" + r"[ -]?".join(d) + r"(?!\d)"), "[LENDER_CONTACT]", True))
    out += [(regex.compile(regex.escape(e), regex.IGNORECASE), "[LENDER_CONTACT]", False) for e in emails]
    out += [(regex.compile(r"(?<![\w.@-])" + regex.escape(u) + r"(?![\w@])", regex.IGNORECASE), "[LENDER_UPI]", False)
            for u in upis]
    return tuple(out)


def _candidates(s: str, borrower_name: str | None, lender: LenderConfig | None) -> list[Cand]:
    """Collect all PII candidate spans of ``s`` with their priority."""
    a = s.translate(_DEV)
    c: list[Cand] = []
    if borrower_name and len(borrower_name.strip()) >= 2:
        c += [(0, m.start(), m.end(), "[NAME]") for m in _name_pattern(borrower_name).finditer(s)]
    if lender:
        al = lender.contact_allowlist
        for pat, mask, on_digits in _lender_patterns(
            tuple(al.get("phones", [])), tuple(al.get("emails", [])),
            tuple(lender.payment_channels_allowlist.get("upi_ids", [])),
        ):
            c += [(1, m.start(), m.end(), mask) for m in pat.finditer(a if on_digits else s)]
    for m in _AADHAAR.finditer(a):
        if verhoeff_valid(_digits_only(m.group(0))) and not _is_money(a, m.start(), m.end()):
            c.append((2, m.start(), m.end(), "[AADHAAR]"))
    for m in _CARD.finditer(a):
        d = _digits_only(m.group(0))
        if 13 <= len(d) <= 19 and luhn_valid(d) and not _is_money(a, m.start(), m.end()):
            c.append((3, m.start(), m.end(), "[CARD]"))
    c += [(4, m.start(), m.end(), "[PAN]") for m in _PAN.finditer(s)]
    c += [(5, m.start(), m.end(), "[UPI]") for m in _UPI.finditer(s)]
    c += [(6, m.start(), m.end(), "[EMAIL]") for m in _EMAIL.finditer(s)]
    for m in _PHONE.finditer(a):
        if len(_digits_only(m.group(1))) == 10 and not _is_money(a, m.start(), m.end()):
            c.append((7, m.start(), m.end(), "[PHONE]"))
    for m in _PINCODE.finditer(a):
        c.append((7, m.start("d"), m.end("d"), "[PINCODE]"))
    words = list(_NONSPACE.finditer(a))
    starts = [w.start() for w in words]
    for m in _DIGITS.finditer(a):
        d = _digits_only(m.group(0))
        if 4 <= len(d) <= 8 and _near(words, starts, m.start(), m.end(), _SECRET_WORDS, a):
            c.append((8, m.start(), m.end(), "[SECRET]"))  # secrets are never exempted as money
        elif 9 <= len(d) <= 18 and not _is_money(a, m.start(), m.end()) and _near(
            words, starts, m.start(), m.end(), _ACCOUNT_WORDS, a
        ):
            c.append((9, m.start(), m.end(), "[ACCOUNT]"))
    for st, en, d in spoken_digit_runs(s):
        if len(d) == 12 and d[0] in "23456789" and verhoeff_valid(d):
            c.append((2, st, en, "[AADHAAR]"))
        elif 13 <= len(d) <= 19 and luhn_valid(d):
            c.append((3, st, en, "[CARD]"))
        elif len(d) == 10 and d[0] in "6789":
            c.append((7, st, en, "[PHONE]"))
        elif 4 <= len(d) <= 8 and _near(words, starts, st, en, _SECRET_WORDS, a):
            c.append((8, st, en, "[SECRET]"))
        elif 9 <= len(d) <= 18 and _near(words, starts, st, en, _ACCOUNT_WORDS, a):
            c.append((9, st, en, "[ACCOUNT]"))
    return c


def _accepted(text: str, borrower_name: str | None, lender: LenderConfig | None) -> list[tuple[int, int, str]]:
    """Resolve overlapping candidates first-match-wins; returns accepted (start, end, mask) sorted by start."""
    blocked = [(m.start(), m.end()) for m in _MASK_RE.finditer(text)]
    accepted: list[tuple[int, int, str]] = []
    for _, st, en, mask in sorted(_candidates(text, borrower_name, lender), key=lambda x: (x[0], x[1])):
        if any(not (en <= a or st >= b) for a, b, _ in accepted) or any(not (en <= a or st >= b) for a, b in blocked):
            continue
        accepted.append((st, en, mask))
    accepted.sort()
    return accepted


def redact(text: str, borrower_name: str | None = None, lender: LenderConfig | None = None) -> str:
    """Return ``text`` with PII masked. Idempotent: ``redact(redact(x)) == redact(x)``."""
    if not text:
        return text
    accepted = _accepted(text, borrower_name, lender)
    if not accepted:
        return text
    out: list[str] = []
    pos = 0
    for st, en, mask in accepted:
        out.append(text[pos:st])
        out.append(mask)
        pos = en
    out.append(text[pos:])
    return "".join(out)


def redact_with_secrets(text: str, borrower_name: str | None = None, lender: LenderConfig | None = None
                        ) -> tuple[str, list[str]]:
    """Redact ``text`` and also return the ASCII digit strings masked as [SECRET] (one span search)."""
    if not text:
        return text, []
    accepted = _accepted(text, borrower_name, lender)
    if not accepted:
        return text, []
    a = text.translate(_DEV)
    out: list[str] = []
    secrets: list[str] = []
    pos = 0
    for st, en, mask in accepted:
        out.append(text[pos:st])
        out.append(mask)
        if mask == "[SECRET]" and (d := _digits_only(a[st:en])):
            secrets.append(d)
        pos = en
    out.append(text[pos:])
    return "".join(out), secrets


def secret_digits(text: str, borrower_name: str | None = None, lender: LenderConfig | None = None) -> list[str]:
    """ASCII digit strings that ``redact`` would mask as [SECRET] (OTPs, PINs) in ``text``."""
    a = text.translate(_DEV)
    return [d for st, en, m in _accepted(text, borrower_name, lender) if m == "[SECRET]"
            if (d := _digits_only(a[st:en]))]


def _mask_known(red: str, secrets: set[str]) -> str:
    """Mask digits already seen as a secret earlier in the call, wherever they are repeated."""
    for d in sorted(secrets, key=len, reverse=True):
        a = red.translate(_DEV)
        spans = [(m.start(), m.end()) for m in regex.finditer(r"(?<!\d)" + regex.escape(d) + r"(?!\d)", a)]
        for st, en in reversed(spans):
            red = red[:st] + "[SECRET]" + red[en:]
    return red


def redact_call(call: CallRecord, lender: LenderConfig | None = None) -> list[str]:
    """Redact every turn of a call (same indices as ``call.turns``).

    A secret masked in one turn is masked wherever its digits are repeated later in the call, so an
    agent echoing an OTP never leaks it even without a trigger word nearby.
    """
    secrets: set[str] = set()
    out: list[str] = []
    for t in call.turns:
        red, found = redact_with_secrets(t.text, call.borrower_name, lender)
        out.append(_mask_known(red, secrets) if secrets else red)
        secrets.update(found)
    return out


def redact_obj(obj: Any, borrower_name: str | None = None, lender: LenderConfig | None = None) -> Any:
    """Recursively redact every string inside dicts and lists (for tool arguments and logs)."""
    if isinstance(obj, str):
        return redact(obj, borrower_name, lender)
    if isinstance(obj, dict):
        return {k: redact_obj(v, borrower_name, lender) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [redact_obj(v, borrower_name, lender) for v in obj]
    return obj


def mask_types(texts: Iterable[str]) -> set[str]:
    """Return the set of mask tokens (e.g. ``[PAN]``) that occur in ``texts``."""
    found: set[str] = set()
    for t in texts:
        found.update(m.group(0) for m in _MASK_RE.finditer(t))
    return found
