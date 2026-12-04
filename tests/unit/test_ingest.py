"""Ingestion tests: one per input adapter, plus lenient/strict and dead letters."""

import json
from pathlib import Path

import pytest

from callguard.ingest.adapters import parse_text_transcript, role_to_speaker
from callguard.ingest.loader import load_records, write_report
from callguard.models import Speaker
from tests.helpers import PACK, ROOT

EXAMPLES = ROOT / "data" / "external_examples"


def test_messages_adapter() -> None:
    """Chat-style messages map roles to speakers and aliases to CallRecord fields."""
    res = load_records(EXAMPLES / "chat_messages.jsonl", pack=PACK)
    assert not res.dead_letters and len(res.records) == 3
    r = res.records[0]
    assert r.call_id == "ext-chat-001" and r.borrower_id == "cust-77" and r.started_at is not None
    assert [t.speaker for t in r.turns] == [Speaker.AGENT, Speaker.CUSTOMER, Speaker.AGENT, Speaker.CUSTOMER]
    assert [t.idx for t in r.turns] == [0, 1, 2, 3]


def test_text_adapter_with_hindi_labels() -> None:
    """A .txt transcript with English and Hindi speaker labels."""
    res = load_records(EXAMPLES / "call_0001.txt")
    r = res.records[0]
    assert r.call_id == "call_0001"
    assert [t.speaker for t in r.turns] == [Speaker.AGENT, Speaker.CUSTOMER, Speaker.AGENT, Speaker.CUSTOMER]
    assert "पुलिस" in r.turns[2].text


def test_vendor_export_string_transcript_aliases_and_ignored_keys() -> None:
    """String transcript field, from/customer_id/start_time aliases, unknown keys listed once."""
    res = load_records(EXAMPLES / "vendor_export.jsonl", pack=PACK)
    by_id = {r.call_id: r for r in res.records}
    r = by_id["ext-vendor-001"]
    assert r.caller_cli == "9876543210" and r.borrower_id == "cust-12" and len(r.turns) == 3
    assert r.started_at is not None and r.started_at.utcoffset() is not None and r.warnings  # naive -> localised
    assert r.loan.amount_due is not None
    assert "ext-vendor-002" in by_id and by_id["ext-vendor-002"].caller_cli == "1600123456"
    ignored = res.report["formats"]["callguard"]["ignored_keys"]
    assert "vendor" in ignored and "unmapped_vendor_field" in ignored


def test_no_silent_drop_and_dead_letters_name_their_error() -> None:
    """valid + dead-lettered == input lines; every dead letter has a reason."""
    res = load_records(EXAMPLES, pack=PACK)
    assert len(res.records) + len(res.dead_letters) == res.input_lines == 7
    assert res.dead_letters and all(d.errors and d.source_file for d in res.dead_letters)
    assert res.dead_letters[0].call_id == "ext-vendor-003"


def test_invalid_json_line_is_dead_lettered(tmp_path: Path) -> None:
    """A line that is not JSON becomes a dead letter with its line number."""
    p = tmp_path / "x.jsonl"
    p.write_text('{"call_id": "a", "turns": []}\nnot json\n[1,2]\n\n{"call_id": "b", "turns": []}\n', encoding="utf-8")
    res = load_records(p)
    assert [r.call_id for r in res.records] == ["a", "b"]
    assert [(d.line_no) for d in res.dead_letters] == [2, 3]
    assert res.input_lines == 4


def test_only_call_id_and_turns_needed_and_na_policies_listed() -> None:
    """A minimal record is accepted; the report names the policies that will be N/A."""
    res = load_records(EXAMPLES / "chat_messages.jsonl", pack=PACK)
    na = res.report["formats"]["messages"]["na_policies"]
    assert na["P04"] == 3 and na["P07"] == 3 and na["P01"] == 1


def test_strict_mode_rejects_what_lenient_accepts(tmp_path: Path) -> None:
    """Unknown keys and naive datetimes pass leniently and fail strictly."""
    p = tmp_path / "x.jsonl"
    p.write_text(json.dumps({"call_id": "a", "turns": [], "extra": 1, "started_at": "2026-12-01T10:00:00"}) + "\n")
    assert len(load_records(p).records) == 1
    assert len(load_records(p, strict=True).dead_letters) == 1


def test_directory_and_unknown_format(tmp_path: Path) -> None:
    """A directory is read recursively; a bad --format is an error."""
    assert len(load_records(EXAMPLES).records) == 6
    with pytest.raises(ValueError):
        load_records(EXAMPLES, format="csv")


def test_write_report(tmp_path: Path) -> None:
    """ingest_report.json and dead_letter.jsonl are written."""
    write_report(load_records(EXAMPLES, pack=PACK), tmp_path)
    assert json.loads((tmp_path / "ingest_report.json").read_text())["valid"] == 6
    assert (tmp_path / "dead_letter.jsonl").read_text().strip()


def test_role_and_text_helpers() -> None:
    """Role mapping and label parsing helpers."""
    assert role_to_speaker("Assistant") == "agent" and role_to_speaker("ग्राहक") == "customer"
    assert role_to_speaker("tool") == "unknown"
    turns = parse_text_transcript("Agent: hello\nthere\nUSER: hi")
    assert [(t["speaker"], t["text"]) for t in turns] == [("agent", "hello there"), ("customer", "hi")]
