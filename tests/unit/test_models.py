"""Tests for data contracts."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from callguard.models import (
    CallRecord,
    Evidence,
    Finding,
    Layer,
    Outcome,
    Severity,
    ToolCall,
    ToolName,
)
from callguard.schema_gen import build_schema

STRICT = {"strict": True}


def rec(**kw: object) -> dict[str, object]:
    """Minimal valid record dict."""
    base: dict[str, object] = {"call_id": "c1", "turns": [{"idx": 0, "speaker": "agent", "text": "hi"}]}
    base.update(kw)
    return base


def test_minimal_record_defaults() -> None:
    """Only call_id and turns are required."""
    r = CallRecord.model_validate(rec())
    assert r.agent_id == "unknown" and r.borrower_tz == "Asia/Kolkata" and r.loan.amount_due is None


def test_empty_transcript_ok() -> None:
    """An empty transcript is a valid record."""
    assert CallRecord.model_validate({"call_id": "c", "turns": []}).turns == []


def test_unknown_keys_ignored_lenient_rejected_strict() -> None:
    """Extra keys: ignored by default, an error in strict mode (also nested)."""
    CallRecord.model_validate(rec(foo=1))
    with pytest.raises(ValidationError):
        CallRecord.model_validate(rec(foo=1), context=STRICT)
    bad = rec(turns=[{"idx": 0, "speaker": "agent", "text": "x", "zzz": 1}])
    CallRecord.model_validate(bad)
    with pytest.raises(ValidationError):
        CallRecord.model_validate(bad, context=STRICT)


def test_naive_datetime_lenient_localised_strict_rejected() -> None:
    """Naive timestamps get borrower_tz plus a warning leniently; strict rejects."""
    r = CallRecord.model_validate(rec(started_at="2026-12-04T10:00:00"))
    assert r.started_at is not None and r.started_at.utcoffset() is not None
    assert r.warnings and "naive" in r.warnings[0]
    with pytest.raises(ValidationError):
        CallRecord.model_validate(rec(started_at="2026-12-04T10:00:00"), context=STRICT)


def test_aware_datetime_kept() -> None:
    """Aware timestamps are untouched and give no warning."""
    r = CallRecord.model_validate(rec(started_at="2026-12-04T19:20:05+05:30"))
    assert r.warnings == []


def test_turn_indices_must_be_contiguous() -> None:
    """Turn idx must be 0..n-1 in order."""
    with pytest.raises(ValidationError):
        CallRecord.model_validate(rec(turns=[{"idx": 1, "speaker": "agent", "text": "x"}]))


def test_tool_call_turn_must_exist() -> None:
    """A tool call may only reference an existing turn (the last turn is fine)."""
    CallRecord.model_validate(rec(tool_calls=[{"turn_idx": 0, "name": "lookup_account"}]))
    with pytest.raises(ValidationError):
        CallRecord.model_validate(rec(tool_calls=[{"turn_idx": 5, "name": "lookup_account"}]))


def test_ended_before_started_rejected() -> None:
    """ended_at must not precede started_at; equal is fine."""
    t0, t1 = "2026-12-04T10:00:00+05:30", "2026-12-04T09:00:00+05:30"
    with pytest.raises(ValidationError):
        CallRecord.model_validate(rec(started_at=t0, ended_at=t1))
    CallRecord.model_validate(rec(started_at=t0, ended_at=t0))


def test_unknown_tool_maps_to_other_leniently() -> None:
    """Unknown tool names become OTHER in lenient mode and fail in strict mode."""
    assert ToolCall.model_validate({"turn_idx": 0, "name": "frobnicate"}).name == ToolName.OTHER
    with pytest.raises(ValidationError):
        ToolCall.model_validate({"turn_idx": 0, "name": "frobnicate"}, context=STRICT)


def test_tool_args_typed_in_strict_only() -> None:
    """Wrong argument types fail only in strict mode."""
    data = {"turn_idx": 0, "name": "offer_settlement", "args": {"amount": "not-a-number"}}
    ToolCall.model_validate(data)
    with pytest.raises(ValidationError):
        ToolCall.model_validate(data, context=STRICT)


def test_violation_requires_evidence() -> None:
    """A VIOLATION finding without evidence is invalid."""
    kw = dict(policy_id="P01", check_id="P01.x", layer=Layer.DETERMINISTIC, severity=Severity.HIGH,
              confidence=1.0, rationale="r")
    with pytest.raises(ValidationError):
        Finding(outcome=Outcome.VIOLATION, **kw)  # type: ignore[arg-type]
    Finding(outcome=Outcome.VIOLATION, evidence=[Evidence(turn_idx=None, quote="q", field="f")], **kw)  # type: ignore[arg-type]


def test_schema_file_is_current() -> None:
    """The committed JSON schema matches the model."""
    path = Path(__file__).parents[2] / "schema" / "callrecord.schema.json"
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(json.dumps(build_schema()))
