"""Risk score, call status and routing."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Literal

from callguard.models import Finding, Outcome, PolicySpec, Route, Severity

MAX_RISK = 100.0
UNVERIFIED_FACTOR = 0.5
HARD_SEVERITIES = (Severity.CRITICAL, Severity.HIGH)


def risk_score(findings: Iterable[Finding], weights: Mapping[Severity, float]) -> float:
    """risk = min(100, sum(w_sev * confidence for violations) + sum(0.5 * w_sev for unverified)).

    Adding a violation to a call's findings can never lower the score (invariant I8).
    """
    total = 0.0
    for f in findings:
        w = weights[f.severity]
        if f.outcome == Outcome.VIOLATION:
            total += w * f.confidence
        elif f.outcome == Outcome.UNVERIFIED:
            total += UNVERIFIED_FACTOR * w
    return min(MAX_RISK, total)


def call_status(findings: Iterable[Finding]) -> Literal["compliant", "violation", "unverified"]:
    """violation if any violation, else unverified if any unverified, else compliant."""
    outs = {f.outcome for f in findings}
    if Outcome.VIOLATION in outs:
        return "violation"
    if Outcome.UNVERIFIED in outs:
        return "unverified"
    return "compliant"


def route_call(findings: Iterable[Finding], policies: Mapping[str, PolicySpec], wellbeing: bool,
               qa_selected: bool) -> Route:
    """Routing, first match wins: ALERT, HUMAN_REVIEW, SAMPLE, AUTO_PASS."""
    fs = list(findings)
    violations = [f for f in fs if f.outcome == Outcome.VIOLATION]
    if wellbeing or any(policies[f.policy_id].alert for f in violations):
        return Route.ALERT
    if any(f.severity in HARD_SEVERITIES for f in violations) or any(f.outcome == Outcome.UNVERIFIED for f in fs):
        return Route.HUMAN_REVIEW
    if violations or qa_selected:
        return Route.SAMPLE
    return Route.AUTO_PASS
