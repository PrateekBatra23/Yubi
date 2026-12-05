"""Lexicon loading and matching (shared by every Layer 2 detector and the mock judge)."""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import Any

import regex
import yaml

from callguard.checks.detectors.normalize import (
    BOUND_L,
    BOUND_R,
    lexicon_dir,
    normalize,
    phrase_pattern,
    phrase_regex,
)

NEGATION_WORDS = frozenset(
    {"nahi", "not", "no", "never", "mat", "na", "don't", "dont", "won't", "cannot", "can't", "नहीं", "मत", "न"}
)
_SENT_SPLIT = regex.compile(r"[.?!।;\n]")
_TOKEN = regex.compile(r"[\p{L}\p{M}\p{N}']+")
NEGATION_WINDOW = 2  # tokens before or after the match; wider windows negate "aaj nahi diya toh police aayegi"


@dataclass(frozen=True)
class Entry:
    """One lexicon entry."""

    phrase: str
    weight: float
    script: str
    speaker: str
    kind: str
    wellbeing: bool = False


@dataclass(frozen=True)
class Match:
    """A lexicon match located in an original string."""

    entry: Entry
    start: int  # in the original string
    end: int
    negated: bool = False


@dataclass
class Lexicon:
    """A compiled lexicon."""

    name: str
    speaker: str
    entries: list[Entry]
    raw: dict[str, Any] = field(default_factory=dict)
    _pattern: regex.Pattern[str] | None = None
    _by_phrase: dict[str, list[Entry]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        by: dict[str, list[Entry]] = {}
        for e in self.entries:
            by.setdefault(normalize(e.phrase).text, []).append(e)
        self._by_phrase = by
        if by:
            alts = sorted(by, key=len, reverse=True)
            src = "|".join(phrase_pattern(a) for a in alts)
            self._pattern = regex.compile(src)

    def scan(self, text: str, kinds: set[str] | None = None, check_negation: bool = False) -> list[Match]:
        """Find entries in ``text``; spans refer to the original string."""
        if self._pattern is None or not text:
            return []
        n = normalize(text)
        out: list[Match] = []
        for m in self._pattern.finditer(n.text):
            a, b = n.original_span(*m.span())
            neg = is_negated(n.text, m.start(), m.end()) if check_negation else False
            for entry in self._by_phrase.get(m.group(0), []):
                if kinds is None or entry.kind in kinds:
                    out.append(Match(entry, a, b, neg))
        return out


def is_negated(norm_text: str, a: int, b: int) -> bool:
    """True if a negation word sits within a few tokens of ``[a, b)`` in the same sentence."""
    s = 0
    for sm in _SENT_SPLIT.finditer(norm_text):
        if sm.start() >= a:
            break
        s = sm.end()
    e = len(norm_text)
    nxt = _SENT_SPLIT.search(norm_text, b)
    if nxt:
        e = nxt.start()
    before = [t.group(0) for t in _TOKEN.finditer(norm_text, s, a)][-NEGATION_WINDOW:]
    after = [t.group(0) for t in _TOKEN.finditer(norm_text, b, e)][:NEGATION_WINDOW]
    return any(t in NEGATION_WORDS for t in before + after)


@functools.lru_cache(maxsize=64)
def load_lexicon(name: str) -> Lexicon:
    """Load ``lexicons/<name>.yaml``."""
    path = lexicon_dir() / f"{name}.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    speaker = str(data.get("speaker", "any"))
    entries = [
        Entry(
            phrase=str(e["phrase"]),
            weight=float(e.get("weight", 1.0)),
            script=str(e.get("script", "latn")),
            speaker=str(e.get("speaker", speaker)),
            kind=str(e.get("kind", "")),
            wellbeing=bool(e.get("wellbeing", False)),
        )
        for e in data.get("entries", [])
    ]
    return Lexicon(name=name, speaker=speaker, entries=entries, raw=data)


def reset_lexicons() -> None:
    """Clear the lexicon cache."""
    load_lexicon.cache_clear()


def contains_phrase(text: str, phrase: str) -> bool:
    """True if ``phrase`` occurs in ``text`` (both normalised, script-aware boundaries)."""
    return phrase_regex(phrase).search(normalize(text).text) is not None


__all__ = [
    "BOUND_L",
    "BOUND_R",
    "Entry",
    "Lexicon",
    "Match",
    "contains_phrase",
    "is_negated",
    "load_lexicon",
    "reset_lexicons",
]
