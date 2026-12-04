"""Generate the published CallRecord JSON schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from callguard.models import CallRecord


def build_schema() -> dict[str, Any]:
    """Return the CallRecord JSON schema as a dict."""
    return CallRecord.model_json_schema()


def write_schema(path: str | Path) -> None:
    """Write the schema to ``path`` deterministically (sorted keys, trailing newline)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(build_schema(), indent=2, sort_keys=True, ensure_ascii=False)
    p.write_text(text + "\n", encoding="utf-8")
