"""Normaliser and lexicon tests, including the Devanagari word-boundary requirement."""

from pathlib import Path

import pytest
import yaml

from callguard.checks.detectors.lexicon_data import contains_phrase, load_lexicon
from callguard.checks.detectors.normalize import normalize

LEX_DIR = Path(__file__).parents[2] / "lexicons"


def test_devanagari_boundary_matches_phrase_and_rejects_longer_word() -> None:
    """ओटीपी बताइए matches; a phrase inside a longer word does not (no word-boundary escapes)."""
    lex = load_lexicon("credential_request")
    assert {m.entry.phrase for m in lex.scan("ओटीपी बताइए")} >= {"ओटीपी", "बताइए"}
    assert lex.scan("ओटीपीबताइए") == []
    assert lex.scan("topinion fopinions") == []
    assert [m.entry.phrase for m in lex.scan("tell me your OTP.")][-1] == "otp"


def test_devanagari_matra_is_part_of_the_word() -> None:
    """A vowel sign is not a boundary: 'पिन' must not match inside 'पिनकोड'."""
    assert not contains_phrase("पिनकोड", "पिन")
    assert contains_phrase("मेरा पिन है", "पिन")


def test_normalisation_and_offsets() -> None:
    """NFKC, lowercase, zero-width removal, whitespace collapse, spelling folds, offset map."""
    n = normalize("  Nahin​   PAISA ")
    assert n.text == "nahi paise"
    a, b = n.original_span(0, 4)
    assert "  Nahin​   PAISA "[a:b].strip("​").startswith("Nahin")
    assert normalize("ＡＢＣ").text == "abc"


def test_translit_folding_variants_match_same_phrase() -> None:
    """Spelling variants fold to the lexicon's canonical form."""
    lex = load_lexicon("abuse_threat")
    for text in ("tum bewakoof ho", "tum bevakoof ho", "Tum BEWAKUF ho"):
        assert [m.entry.phrase for m in lex.scan(text)] == ["bewakoof"]


def test_negation_flag() -> None:
    """A negation word near the match marks it negated (only when asked)."""
    lex = load_lexicon("abuse_threat")
    assert lex.scan("main aapko dhamki nahi de raha", check_negation=True)[0].negated
    assert not lex.scan("aap ko dhamki milegi", check_negation=True)[0].negated


@pytest.mark.parametrize("path", sorted(LEX_DIR.glob("*.yaml")), ids=lambda p: p.stem)
def test_lexicon_files_are_well_formed(path: Path) -> None:
    """Every lexicon entry has a phrase, a weight in 0..1 and a script that matches its letters."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if "entries" not in data:
        return
    assert data.get("speaker") in {"agent", "customer", "any"}
    for e in data["entries"]:
        assert e["phrase"].strip() and 0 <= e["weight"] <= 1
        has_deva = any("ऀ" <= ch <= "ॿ" for ch in e["phrase"])
        assert (e["script"] == "deva") == has_deva, e
