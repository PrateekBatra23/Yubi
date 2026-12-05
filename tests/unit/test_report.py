"""The HTML report."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from callguard.report.render import highlight
from tests.helpers import ROOT


def test_highlight_escapes_html_and_marks_quotes() -> None:
    """Evidence quotes are wrapped in <mark>; everything else, including injected markup, is escaped."""
    out = str(highlight('<script>alert(1)</script> police aayegi & more', ["police aayegi", "missing"]))
    assert "<mark>police aayegi</mark>" in out and "&lt;script&gt;" in out and "<script>" not in out and "&amp;" in out
    assert str(highlight("plain <b>", [])) == "plain &lt;b&gt;"
    both = str(highlight("aaa bbb", ["aaa", "aaa bbb"]))
    assert both == "<mark>aaa bbb</mark>"  # the longest quote wins; no nested marks


def run_cli(*args: str, cwd: Path = ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run the CLI in a subprocess."""
    return subprocess.run([sys.executable, "-m", "callguard", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd,
                          env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", **(env or {})})


def test_report_from_an_audit_is_self_contained_and_shows_evidence(tmp_path: Path) -> None:
    """audit -> eval -> report: sections present, evidence highlighted, no external assets, no raw PII."""
    out = tmp_path / "out"
    src = tmp_path / "calls.jsonl"
    src.write_text("\n".join((ROOT / "data/sample/calls.jsonl").read_text(encoding="utf-8").splitlines()[:60]) + "\n", encoding="utf-8")
    lab = tmp_path / "labels.jsonl"
    lab.write_text("\n".join((ROOT / "data/sample/labels.jsonl").read_text(encoding="utf-8").splitlines()[:60]) + "\n", encoding="utf-8")
    assert run_cli("audit", "--input", str(src), "--out", str(out)).returncode == 0
    assert run_cli("eval", "--verdicts", str(out / "verdicts.jsonl"), "--labels", str(lab), "--out", str(out)).returncode == 0
    r = run_cli("report", "--out", str(out))
    assert r.returncode == 0, r.stderr
    page = (out / "report.html").read_text(encoding="utf-8")
    for needle in ("calls audited", "compliant", "Review queue", "Wilson", "Agent versions", "policy pack", "commit"):
        assert needle.lower() in page.lower(), needle
    assert "<mark>" in page and "<details>" in page
    assert not re.search(r'(src|href)=["\']https?://', page) and "<link" not in page and "<script" not in page
    assert not re.search(r"(?<!\d)[6-9]\d{9}(?!\d)", page)  # no raw mobile numbers
    assert "P01" in page and "precision" in page.lower()


def test_report_without_transcripts_still_renders(tmp_path: Path) -> None:
    """If the input file is gone the queue still lists findings."""
    out = tmp_path / "out"
    src = tmp_path / "c.jsonl"
    src.write_text("\n".join((ROOT / "data/sample/calls.jsonl").read_text(encoding="utf-8").splitlines()[:30]) + "\n", encoding="utf-8")
    assert run_cli("audit", "--input", str(src), "--out", str(out)).returncode == 0
    meta = json.loads((out / "run_meta.json").read_text())
    meta["input"] = str(tmp_path / "gone.jsonl")
    (out / "run_meta.json").write_text(json.dumps(meta))
    shutil.rmtree(out / "state.db", ignore_errors=True)
    assert run_cli("report", "--out", str(out)).returncode == 0
    assert "Transcript not available" in (out / "report.html").read_text(encoding="utf-8")
