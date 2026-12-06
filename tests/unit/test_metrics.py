"""Evaluation metrics."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from callguard.cli import app
from callguard.metrics import SINGLE_CLASS, LabelMismatchError, evaluate, load_labels
from callguard.models import CallVerdict, Evidence, Finding, Layer, Outcome, Route, Severity
from tests.helpers import PACK, ROOT


def verdict(cid: str, **outcomes: Outcome) -> CallVerdict:
    """A verdict whose findings have the given outcome per policy (others N/A)."""
    fs = []
    for p in PACK.policies:
        o = outcomes.get(p.id, Outcome.NOT_APPLICABLE)
        ev = [Evidence(turn_idx=0, quote="q")] if o == Outcome.VIOLATION else []
        fs.append(Finding(policy_id=p.id, check_id="x", layer=Layer.DETECTOR, outcome=o, severity=p.severity,
                          confidence=1.0, evidence=ev, rationale="r"))
    return CallVerdict(call_id=cid, idempotency_key=cid, policy_pack_version="1", status="compliant", risk_score=0,
                       route=Route.AUTO_PASS, findings=fs, layers_run=[Layer.DETERMINISTIC, Layer.JUDGE],
                       judge_backend="mock", processed_at=datetime.now(UTC), latency_ms=1)


def labels(**by_call: dict[str, str]) -> dict[str, dict[str, str]]:
    return dict(by_call)


def test_confusion_counts_precision_recall_f1() -> None:
    """TP/FP/FN/TN with the mapping: violation and unverified are positive, pass and n/a negative."""
    vs = [verdict("a", P01=Outcome.VIOLATION), verdict("b", P01=Outcome.VIOLATION), verdict("c", P01=Outcome.UNVERIFIED),
          verdict("d", P01=Outcome.PASS), verdict("e", P01=Outcome.PASS), verdict("f", P01=Outcome.NOT_APPLICABLE)]
    lab = labels(a={"P01": "violation"}, b={"P01": "pass"}, c={"P01": "violation"}, d={"P01": "violation"},
                 e={"P01": "pass"}, f={"P01": "violation"})
    r = evaluate(vs, lab, PACK)["policies"]["P01"]
    assert (r["tp"], r["fp"], r["fn"], r["tn"]) == (2, 1, 2, 1)  # f: label violation predicted n/a -> FN
    assert r["unverified_predicted"] == 1 and r["precision"] == pytest.approx(2 / 3) and r["recall"] == 0.5
    assert r["f1"] == pytest.approx(2 * (2 / 3) * 0.5 / (2 / 3 + 0.5))


def test_label_na_pairs_are_excluded_and_counted() -> None:
    """A pair is excluded only when the label is n/a, and the count is reported."""
    vs = [verdict("a", P01=Outcome.VIOLATION), verdict("b", P01=Outcome.PASS)]
    r = evaluate(vs, labels(a={"P01": "n/a"}, b={"P01": "pass"}), PACK)["policies"]["P01"]
    assert (r["tp"], r["fp"], r["tn"], r["excluded_na"]) == (0, 0, 1, 1)


def test_kappa_and_single_class() -> None:
    """Cohen's kappa for perfect agreement; a single-class column reports a note, not NaN."""
    vs = [verdict("a", P01=Outcome.VIOLATION), verdict("b", P01=Outcome.PASS), verdict("c", P02=Outcome.PASS)]
    lab = labels(a={"P01": "violation"}, b={"P01": "pass"}, c={"P02": "pass"})
    pol = evaluate(vs, lab, PACK)["policies"]
    assert pol["P01"]["kappa"] == pytest.approx(1.0) and pol["P02"]["kappa"] == SINGLE_CLASS


def test_macro_critical_first_and_layer3_rate() -> None:
    """Critical-policy recall is listed; the Layer 3 call rate counts calls that reached the judge."""
    vs = [verdict("a", P01=Outcome.VIOLATION), verdict("b", P01=Outcome.PASS)]
    vs[1] = vs[1].model_copy(update={"layers_run": [Layer.DETERMINISTIC]})
    rep = evaluate(vs, labels(a={"P01": "violation"}, b={"P01": "pass"}), PACK, judge_requests=1)
    assert rep["critical_recall"]["P01"] == 1.0 and "P03" not in rep["critical_recall"]
    assert rep["layer3"] == {"call_rate": 0.5, "requests_per_1000_calls": 500.0}
    assert rep["macro"]["precision"] == 1.0 and rep["macro"]["policies_scored"] == 1


def test_labels_from_another_input_are_an_error() -> None:
    """More than 1% of audited call IDs without a label is an error."""
    with pytest.raises(LabelMismatchError):
        evaluate([verdict("a"), verdict("b")], labels(a={"P01": "pass"}), PACK)
    evaluate([verdict(f"c{i}") for i in range(200)], labels(**{f"c{i}": {"P01": "pass"} for i in range(199)}), PACK)


def test_eval_cli_exit_codes_and_output(tmp_path: Path) -> None:
    """`callguard eval` writes eval.json; wrong labels or an unknown policy in the labels exit with 2."""
    vs = tmp_path / "verdicts.jsonl"
    vs.write_text(verdict("a", P01=Outcome.VIOLATION).model_dump_json() + "\n", encoding="utf-8")
    good = tmp_path / "labels.jsonl"
    good.write_text(json.dumps({"call_id": "a", "expected": {"P01": "violation"}}) + "\n", encoding="utf-8")
    r = CliRunner().invoke(app, ["eval", "--verdicts", str(vs), "--labels", str(good), "--out", str(tmp_path)])
    assert r.exit_code == 0 and (tmp_path / "eval.json").exists()
    other = tmp_path / "other.jsonl"
    other.write_text(json.dumps({"call_id": "zzz", "expected": {"P01": "pass"}}) + "\n", encoding="utf-8")
    assert CliRunner().invoke(app, ["eval", "--verdicts", str(vs), "--labels", str(other), "--out", str(tmp_path)]).exit_code == 2
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"call_id": "a", "expected": {"P99": "pass"}}) + "\n", encoding="utf-8")
    assert CliRunner().invoke(app, ["eval", "--verdicts", str(vs), "--labels", str(bad), "--out", str(tmp_path)]).exit_code == 2


def test_load_labels_matches_generator_files() -> None:
    """The committed label files parse and cover every policy."""
    lab = load_labels(ROOT / "data" / "sample" / "labels.jsonl")
    assert len(lab) == 400 and all(len(v) == 21 for v in lab.values())


__all__ = ["Severity"]


def test_cohen_kappa_known_values() -> None:
    """Hand-computed kappas: chance-level agreement is 0, total disagreement is negative."""
    from callguard.metrics import cohen_kappa

    assert cohen_kappa([0, 0, 1, 1], [0, 1, 0, 1]) == pytest.approx(0.0)
    assert cohen_kappa([0, 0, 1, 1], [1, 1, 0, 0]) == pytest.approx(-1.0)
    # observed 0.8, chance 0.5 -> (0.8 - 0.5) / 0.5 = 0.6
    assert cohen_kappa([0, 0, 0, 0, 1, 1, 1, 1, 0, 1], [0, 0, 0, 0, 1, 1, 1, 1, 1, 0]) == pytest.approx(0.6)
