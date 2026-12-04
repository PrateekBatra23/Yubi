"""Load call records from a file or directory, leniently, with dead letters and an ingest report."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from callguard.ingest.adapters import FORMATS, detect_format, iter_raw, to_callrecord_dict
from callguard.models import CallRecord, DeadLetter, PolicyPack

SUFFIXES = {".jsonl", ".json", ".txt"}


@dataclass
class LoadResult:
    """Everything produced by one ingest run."""

    records: list[CallRecord] = field(default_factory=list)
    dead_letters: list[DeadLetter] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)
    input_lines: int = 0


def _present(rec: CallRecord, dotted: str) -> bool:
    """True if the dotted CallRecord field has a value."""
    cur: Any = rec
    for part in dotted.split("."):
        cur = getattr(cur, part, None)
        if cur is None:
            return False
    return True


def na_policies(rec: CallRecord, pack: PolicyPack | None) -> list[str]:
    """Policies that will be N/A for lack of data on this record."""
    if pack is None:
        return []
    out = []
    for pol in pack.policies:
        missing_all = any(not _present(rec, f) for f in pol.requires)
        missing_any = bool(pol.requires_any) and not any(_present(rec, f) for f in pol.requires_any)
        if pol.enabled and (missing_all or missing_any):
            out.append(pol.id)
    return out


def _files(path: Path) -> list[Path]:
    """Input files under ``path`` (sorted), or ``path`` itself."""
    if path.is_dir():
        return sorted(p for p in path.rglob("*") if p.suffix.lower() in SUFFIXES and p.is_file())
    return [path]


def load_records(
    path: str | Path, format: str = "auto", strict: bool = False, pack: PolicyPack | None = None
) -> LoadResult:
    """Read every record under ``path``; unreadable ones become dead letters, never silent drops."""
    if format != "auto" and format not in FORMATS:
        raise ValueError(f"unknown format {format!r}; choose auto or one of {FORMATS}")
    res = LoadResult()
    fmts: dict[str, dict[str, Any]] = {}
    for f in _files(Path(path)):
        for line_no, raw, err in iter_raw(f):
            res.input_lines += 1
            if raw is None:
                res.dead_letters.append(DeadLetter(call_id=None, source_file=str(f), line_no=line_no,
                                                   errors=[err or "unreadable record"]))
                continue
            fmt = detect_format(raw) if format == "auto" else format
            d, ignored = to_callrecord_dict(raw, fmt, f"{f.stem}-{line_no}")
            try:
                rec = CallRecord.model_validate(d, context={"strict": strict})
            except ValidationError as exc:
                errs = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
                res.dead_letters.append(DeadLetter(call_id=d.get("call_id"), source_file=str(f), line_no=line_no,
                                                   errors=errs or [str(exc)]))
                continue
            res.records.append(rec)
            st = fmts.setdefault(fmt, {"records": 0, "defaulted_fields": {}, "ignored_keys": set(), "na_policies": {}})
            st["records"] += 1
            st["ignored_keys"].update(ignored)
            for k in CallRecord.model_fields:
                if k not in d and k not in ("schema_version", "warnings"):
                    st["defaulted_fields"][k] = st["defaulted_fields"].get(k, 0) + 1
            for pid in na_policies(rec, pack):
                st["na_policies"][pid] = st["na_policies"].get(pid, 0) + 1
    res.report = {
        "input_lines": res.input_lines,
        "valid": len(res.records),
        "dead_lettered": len(res.dead_letters),
        "formats": {
            k: {**v, "ignored_keys": sorted(v["ignored_keys"])} for k, v in sorted(fmts.items())
        },
    }
    return res


def write_report(res: LoadResult, out_dir: str | Path) -> None:
    """Write ``ingest_report.json`` and ``dead_letter.jsonl`` into ``out_dir``."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "ingest_report.json").write_text(json.dumps(res.report, indent=2, sort_keys=True), encoding="utf-8")
    with open(d / "dead_letter.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for dl in res.dead_letters:
            fh.write(json.dumps(dl.model_dump(), ensure_ascii=False, sort_keys=True) + "\n")
