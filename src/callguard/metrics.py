"""Detection-quality metrics: per-policy precision, recall, F1, Cohen's kappa and Layer 3 call rate.

Mapping: a predicted VIOLATION or UNVERIFIED counts as positive (UNVERIFIED reaches a human and is
also reported separately); PASS and N/A count as negative. A (call, policy) pair is excluded only
when the label is N/A, and the excluded count is reported, so a real violation predicted as N/A is
a false negative.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from callguard.models import CallVerdict, Outcome, PolicyPack, Severity

MISMATCH_LIMIT = 0.01
SINGLE_CLASS = "n/a (single class)"


class LabelMismatchError(Exception):
    """The labels do not belong to the audited input (more than 1% of call IDs differ)."""


def load_labels(path: str | Path) -> dict[str, dict[str, str]]:
    """Read ``labels.jsonl`` into ``{call_id: {policy_id: expected}}``."""
    out: dict[str, dict[str, str]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[row["call_id"]] = row["expected"]
    return out


def load_verdicts(path: str | Path) -> list[CallVerdict]:
    """Read ``verdicts.jsonl``."""
    return [CallVerdict.model_validate_json(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _ratio(num: float, den: float) -> float | None:
    return num / den if den else None


def cohen_kappa(y_true: list[int], y_pred: list[int]) -> float:
    """Cohen's kappa: (observed - chance agreement) / (1 - chance agreement)."""
    n = len(y_true)
    observed = sum(a == b for a, b in zip(y_true, y_pred, strict=True)) / n
    chance = sum(y_true.count(c) * y_pred.count(c) for c in set(y_true) | set(y_pred)) / (n * n)
    return 1.0 if chance == 1.0 else (observed - chance) / (1.0 - chance)


def _kappa(y_true: list[int], y_pred: list[int]) -> float | str:
    """Cohen's kappa, or a note when either column has a single class."""
    if len(set(y_true)) < 2 or len(set(y_pred)) < 2:
        return SINGLE_CLASS
    return cohen_kappa(y_true, y_pred)


def evaluate(verdicts: list[CallVerdict], labels: dict[str, dict[str, str]], pack: PolicyPack | None = None,
             judge_requests: int | None = None) -> dict[str, Any]:
    """Compute the evaluation report.

    Raises:
        LabelMismatchError: if more than 1% of verdict call IDs have no label.
    """
    ids = {v.call_id for v in verdicts}
    missing = ids - set(labels)
    if verdicts and len(missing) / len(ids) > MISMATCH_LIMIT:
        raise LabelMismatchError(
            f"{len(missing)} of {len(ids)} audited call IDs have no label; labels must belong to the same input")
    severity = {p.id: p.severity.value for p in pack.policies} if pack else {}
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    truth: dict[str, list[int]] = defaultdict(list)
    pred: dict[str, list[int]] = defaultdict(list)
    for v in verdicts:
        lab = labels.get(v.call_id)
        if lab is None:
            continue
        for f in v.findings:
            expected = lab.get(f.policy_id)
            c = counts[f.policy_id]
            if expected is None or expected == "n/a":
                c["excluded_na"] += 1
                continue
            positive = f.outcome in (Outcome.VIOLATION, Outcome.UNVERIFIED)
            actual = expected == "violation"
            c["tp" if actual and positive else "fn" if actual else "fp" if positive else "tn"] += 1
            if f.outcome == Outcome.UNVERIFIED:
                c["unverified_predicted"] += 1
            truth[f.policy_id].append(int(actual))
            pred[f.policy_id].append(int(positive))
    policies: dict[str, Any] = {}
    for pid in sorted(counts):
        c = counts[pid]
        p = _ratio(c["tp"], c["tp"] + c["fp"])
        r = _ratio(c["tp"], c["tp"] + c["fn"])
        f1 = _ratio(2 * p * r, p + r) if p is not None and r is not None and (p + r) else None
        policies[pid] = {
            "severity": severity.get(pid), "tp": c["tp"], "fp": c["fp"], "fn": c["fn"], "tn": c["tn"],
            "excluded_na": c["excluded_na"], "unverified_predicted": c["unverified_predicted"],
            "precision": p, "recall": r, "f1": f1, "kappa": _kappa(truth[pid], pred[pid]),
        }
    scored = [x for x in policies.values() if x["tp"] + x["fn"] > 0]
    prec = [x["precision"] for x in scored if x["precision"] is not None]
    rec = [x["recall"] for x in scored if x["recall"] is not None]
    critical = {pid: x["recall"] for pid, x in policies.items() if x["severity"] == Severity.CRITICAL.value}
    judged = sum(1 for v in verdicts if any(int(layer) == 3 for layer in v.layers_run))
    weakest = sorted((pid for pid, x in policies.items() if x["f1"] is not None), key=lambda k: policies[k]["f1"])[:2]
    return {
        "calls_evaluated": len(ids - missing), "calls_without_label": len(missing),
        "mapping": "positive = predicted violation or unverified; negative = pass or n/a; pairs excluded only when the label is n/a",
        "critical_recall": critical,
        "macro": {"precision": sum(prec) / len(prec) if prec else None, "recall": sum(rec) / len(rec) if rec else None,
                  "policies_scored": len(scored)},
        "layer3": {"call_rate": judged / len(verdicts) if verdicts else 0.0,
                   "requests_per_1000_calls": (1000 * judge_requests / len(verdicts)) if judge_requests is not None and verdicts else None},
        "weakest_policies": weakest,
        "policies": policies,
    }


def write_eval(report: dict[str, Any], out_dir: str | Path) -> Path:
    """Write ``eval.json`` and return its path."""
    path = Path(out_dir) / "eval.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path
