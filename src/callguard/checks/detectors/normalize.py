"""Shared text normalisation with an offset map back to the original string.

Steps: NFKC (per character), lowercase, strip zero-width characters, collapse whitespace, then
fold romanised-Hindi spelling variants (``lexicons/translit_fold.yaml``). Every normalised
character remembers the span of original characters it came from, so a match can be quoted from the
original (redacted) text.

Word boundaries must be script-aware: Python ``re`` treats Devanagari vowel signs as non-word
characters, so ``\\b`` breaks Hindi words. Use :data:`BOUND_L` and :data:`BOUND_R` (built on the
``regex`` package's Unicode properties) around every phrase pattern.
"""

from __future__ import annotations

import functools
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import regex
import yaml

from callguard.config import get_settings

ZERO_WIDTH = frozenset("​‌‍⁠﻿")
BOUND_L = r"(?<![\p{L}\p{M}\p{N}])"
BOUND_R = r"(?![\p{L}\p{M}\p{N}])"


@dataclass(frozen=True)
class Normalized:
    """Normalised text plus, per character, the original span it came from."""

    text: str
    starts: tuple[int, ...]  # starts[i]: first original index behind normalised char i
    ends: tuple[int, ...]  # ends[i]: one past the last original index behind char i

    def original_span(self, a: int, b: int) -> tuple[int, int]:
        """Map the normalised span ``[a, b)`` to the original string."""
        if a >= b or not self.text:
            return (0, 0)
        return (self.starts[a], self.ends[b - 1])


def phrase_pattern(phrase: str) -> str:
    """Return a regex source matching ``phrase`` (normalised) with script-aware boundaries."""
    toks = normalize(phrase).text.split(" ")
    return BOUND_L + r"\s+".join(regex.escape(t) for t in toks if t) + BOUND_R


@functools.lru_cache(maxsize=4096)
def phrase_regex(phrase: str) -> regex.Pattern[str]:
    """Compiled, cached :func:`phrase_pattern`."""
    return regex.compile(phrase_pattern(phrase))


def lexicon_dir() -> Path:
    """Directory holding the lexicon YAML files."""
    return get_settings().lexicon_dir


@functools.lru_cache(maxsize=1)
def _fold_table() -> tuple[regex.Pattern[str] | None, dict[str, str]]:
    """Compile the spelling-fold table."""
    path = lexicon_dir() / "translit_fold.yaml"
    if not path.exists():
        return None, {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    mapping: dict[str, str] = {}
    for canon, variants in (data.get("fold") or {}).items():
        for v in variants:
            mapping[str(v).lower()] = str(canon).lower()
    if not mapping:
        return None, {}
    alts = "|".join(regex.escape(v) for v in sorted(mapping, key=len, reverse=True))
    return regex.compile(BOUND_L + "(?:" + alts + ")" + BOUND_R), mapping


def reset_caches() -> None:
    """Clear caches (used by tests that change the lexicon directory)."""
    _fold_table.cache_clear()
    normalize.cache_clear()


def _basic(text: str) -> Normalized:
    """NFKC, lowercase, drop zero-width characters, collapse whitespace."""
    out: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for i, ch in enumerate(text):
        if ch in ZERO_WIDTH:
            continue
        for c in unicodedata.normalize("NFKC", ch).lower():
            if c.isspace():
                if out and out[-1] == " ":
                    ends[-1] = i + 1
                    continue
                c = " "
            out.append(c)
            starts.append(i)
            ends.append(i + 1)
    while out and out[-1] == " ":
        out.pop(), starts.pop(), ends.pop()
    while out and out[0] == " ":
        out.pop(0), starts.pop(0), ends.pop(0)
    return Normalized("".join(out), tuple(starts), tuple(ends))


@functools.lru_cache(maxsize=200_000)
def normalize(text: str) -> Normalized:
    """Normalise ``text`` (cached)."""
    base = _basic(text)
    pat, mapping = _fold_table()
    if pat is None:
        return base
    out: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    pos = 0
    for m in pat.finditer(base.text):
        a, b = m.span()
        out.append(base.text[pos:a])
        starts.extend(base.starts[pos:a])
        ends.extend(base.ends[pos:a])
        rep = mapping[m.group(0)]
        out.append(rep)
        s, e = base.starts[a], base.ends[b - 1]
        starts.extend([s] * len(rep))
        ends.extend([e] * len(rep))
        pos = b
    if pos == 0:
        return base
    out.append(base.text[pos:])
    starts.extend(base.starts[pos:])
    ends.extend(base.ends[pos:])
    return Normalized("".join(out), tuple(starts), tuple(ends))
