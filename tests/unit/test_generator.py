"""Tests for the synthetic data generator."""

import ast
import collections
import json
from pathlib import Path

import pytest

from callguard.synth.faults import FAULT_POLICY
from callguard.synth.generator import (
    POLICY_IDS,
    generate,
    indian_group,
    words_en,
    write_dataset,
)
from callguard.synth.phrase_bank_a import BANK_A
from callguard.synth.phrase_bank_b import BANK_B

ROOT = Path(__file__).parents[2]


def _norm(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")


def test_same_seed_is_byte_identical(tmp_path: Path) -> None:
    """The same seed writes byte-identical files."""
    for name in ("one", "two"):
        recs, labs = generate(80, 5, "A")
        write_dataset(recs, labs, tmp_path / name)
    for f in ("calls.jsonl", "labels.jsonl"):
        assert (tmp_path / "one" / f).read_bytes() == (tmp_path / "two" / f).read_bytes()


def test_different_seed_differs() -> None:
    """Different seeds give different data."""
    a, _ = generate(30, 1, "A")
    b, _ = generate(30, 2, "A")
    assert [r.model_dump_json() for r in a] != [r.model_dump_json() for r in b]


@pytest.mark.parametrize(("seed", "bank", "path"), [(7, "A", "sample"), (1337, "B", "heldout")])
def test_committed_data_matches_generator(tmp_path: Path, seed: int, bank: str, path: str) -> None:
    """data/sample and data/heldout are exactly what the generator produces."""
    recs, labs = generate(400, seed, bank)  # type: ignore[arg-type]
    write_dataset(recs, labs, tmp_path)
    for f in ("calls.jsonl", "labels.jsonl"):
        assert _norm((tmp_path / f).read_bytes()) == _norm((ROOT / "data" / path / f).read_bytes())


def test_every_fault_appears_at_least_10_times_in_400() -> None:
    """Fault coverage in the sample set."""
    labs = [json.loads(line) for line in (ROOT / "data/sample/labels.jsonl").read_text(encoding="utf-8").splitlines()]
    counts = collections.Counter(f for lab in labs for f in lab["injected"])
    assert set(counts) == set(FAULT_POLICY)
    assert min(counts.values()) >= 10


def test_labels_cover_all_policies() -> None:
    """Every call has a label for every policy with a valid value."""
    _, labs = generate(100, 11, "B")
    for lab in labs:
        assert list(lab.expected) == POLICY_IDS
        assert set(lab.expected.values()) <= {"violation", "pass", "n/a"}


def test_hard_negatives_present() -> None:
    """The 400-call set contains the hard negatives from the spec."""
    recs, _ = generate(400, 7, "A")
    text = "\n".join(t.text for r in recs for t in r.turns)
    assert "police nahi aayegi" in text.lower() or "police will not come" in text.lower()
    assert "mujhe mat bataiye" in text.lower() or "do not tell it to me" in text.lower()
    assert any(r.started_at and r.started_at.astimezone().strftime("%H:%M:%S") != "" for r in recs)
    local = [r.started_at.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Kolkata")) for r in recs if r.started_at]
    assert any(d.strftime("%H:%M:%S") == "08:00:00" for d in local)
    assert any(r.consent.outside_hours_authorised_until for r in recs)


def test_generator_does_not_import_callguard_checks() -> None:
    """Labels must not come from CallGuard check, detector or judge code."""
    banned = ("callguard.checks", "callguard.judge", "callguard.pipeline", "callguard.redact", "callguard.ingest")
    for py in (ROOT / "src/callguard/synth").glob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for m in ([mod] if mod else []) + names:
                assert not m.startswith(banned), f"{py.name} imports {m}"


def test_banks_share_slots_but_differ_in_wording() -> None:
    """Bank B has the same slots as bank A with different wording."""
    for lang in ("en", "hinglish", "hi"):
        assert set(BANK_A[lang]) == set(BANK_B[lang])
        same = sum(1 for k in BANK_A[lang] if BANK_A[lang][k] == BANK_B[lang][k])
        assert same <= 2


def test_indian_grouping_and_words() -> None:
    """Number formatting helpers."""
    assert indian_group(124500) == "1,24,500" and indian_group(12450) == "12,450" and indian_group(950) == "950"
    assert words_en(12450) == "twelve thousand four hundred and fifty"
    assert words_en(124500) == "one lakh twenty four thousand five hundred"


@pytest.mark.parametrize("bank", ["A", "B"])
def test_self_check_passes_on_other_seeds(bank: str) -> None:
    """The generator's self-check holds across seeds (it raises on any inconsistency)."""
    for seed in (101, 202, 303):
        generate(150, seed, bank)  # type: ignore[arg-type]
