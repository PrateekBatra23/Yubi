"""Input adapters: convert records in other formats to the CallRecord shape.

Supported formats: ``callguard`` (canonical), ``messages`` (chat-style ``messages`` or
``transcript`` list of ``{role, content}``) and ``text`` (``Agent:`` / ``Customer:`` lines,
including the Hindi labels).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from callguard.models import CallRecord

KNOWN_KEYS = frozenset(CallRecord.model_fields)
ALIASES: dict[str, str] = {
    "id": "call_id",
    "start_time": "started_at",
    "timestamp": "started_at",
    "end_time": "ended_at",
    "from": "caller_cli",
    "cli": "caller_cli",
    "customer_id": "borrower_id",
}
_AGENT_ROLES = {"assistant", "agent", "bot", "ai", "system_agent", "एजेंट"}
_CUSTOMER_ROLES = {"user", "customer", "human", "caller", "borrower", "ग्राहक"}
_LABEL = re.compile(
    r"^\s*(agent|bot|assistant|customer|user|एजेंट|ग्राहक)\s*[:：]\s*(.*)$", re.IGNORECASE | re.UNICODE
)
FORMATS = ("callguard", "messages", "text")


def role_to_speaker(role: object) -> str:
    """Map a role or label to ``agent``, ``customer`` or ``unknown``."""
    r = str(role).strip().lower()
    if r in _AGENT_ROLES:
        return "agent"
    if r in _CUSTOMER_ROLES:
        return "customer"
    return "unknown"


def detect_format(obj: dict[str, Any]) -> str:
    """Detect the format of one raw record."""
    turns = obj.get("turns")
    if isinstance(turns, list) and turns and isinstance(turns[0], dict) and "idx" in turns[0] and "speaker" in turns[0]:
        return "callguard"
    for key in ("messages", "transcript", "turns"):
        v = obj.get(key)
        if isinstance(v, list):
            return "messages"
    if isinstance(obj.get("transcript"), str) or isinstance(obj.get("text"), str):
        return "text"
    if isinstance(turns, list):
        return "callguard"
    return "callguard"


def parse_text_transcript(text: str) -> list[dict[str, Any]]:
    """Split ``Agent: ...`` / ``Customer: ...`` lines into turns (continuation lines are appended)."""
    turns: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = _LABEL.match(line)
        if m:
            turns.append({"idx": len(turns), "speaker": role_to_speaker(m.group(1)), "text": m.group(2).strip()})
        elif turns:
            turns[-1]["text"] = (turns[-1]["text"] + " " + line.strip()).strip()
        else:
            turns.append({"idx": 0, "speaker": "unknown", "text": line.strip()})
    return turns


def _content(v: Any) -> str:
    """Flatten message content (string or list of text parts) to a string."""
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return " ".join(_content(p.get("text") if isinstance(p, dict) else p) for p in v)
    return "" if v is None else str(v)


def to_callrecord_dict(obj: dict[str, Any], fmt: str, default_id: str) -> tuple[dict[str, Any], list[str]]:
    """Convert a raw record to a CallRecord-shaped dict; returns it with the ignored top-level keys."""
    d = dict(obj)
    for src, dst in ALIASES.items():
        if src in d and dst not in d:
            d[dst] = d.pop(src)
    if fmt == "messages":
        raw: list[Any] = next((d.pop(k) for k in ("messages", "transcript", "turns") if isinstance(d.get(k), list)), [])
        d["turns"] = [
            {"idx": i, "speaker": role_to_speaker(m.get("role", m.get("speaker", ""))),
             "text": _content(m.get("content", m.get("text", "")))}
            for i, m in enumerate(raw) if isinstance(m, dict)
        ]
    elif fmt == "text":
        raw_text = d.pop("transcript", None) if isinstance(d.get("transcript"), str) else d.pop("text", "")
        d["turns"] = parse_text_transcript(str(raw_text))
    if "call_id" not in d:
        d["call_id"] = default_id
    d["call_id"] = str(d["call_id"])
    ignored = sorted(k for k in d if k not in KNOWN_KEYS)
    return d, ignored


def iter_raw(path: Path) -> Iterator[tuple[int, dict[str, Any] | None, str | None]]:
    """Yield ``(line_no, record_or_None, error_or_None)`` from a .jsonl, .json or .txt file."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        yield 1, {"call_id": path.stem, "transcript": path.read_text(encoding="utf-8")}, None
        return
    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            yield 1, None, f"invalid JSON: {exc}"
            return
        items = data if isinstance(data, list) else data.get("calls", [data]) if isinstance(data, dict) else []
        for i, it in enumerate(items, 1):
            if isinstance(it, dict):
                yield i, it, None
            else:
                yield i, None, "record is not a JSON object"
        return
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                yield i, None, f"invalid JSON: {exc}"
                continue
            if isinstance(obj, dict):
                yield i, obj, None
            else:
                yield i, None, "record is not a JSON object"
