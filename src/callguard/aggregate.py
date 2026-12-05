"""Combine a policy's findings across layers into one final finding (first matching row wins).

Spec table (docs/SPEC.md, "Combining findings into one final finding per policy"):
any Layer 1/2 VIOLATION wins outright; else a Layer 3 VIOLATION, UNVERIFIED or PASS; else any
remaining UNVERIFIED (a trigger or an ``every_call`` policy that Layer 3 never ran for); else
PASS; else every check returned N/A. ``judge_and_validate`` already downgrades a low-confidence
or evidence-less Layer 3 violation to UNVERIFIED, so this function only needs to look at outcome.
Milestone 7's pipeline is the only other caller; it is written here because invariant I12 needs it
before the rest of the pipeline exists.
"""

from __future__ import annotations

from collections.abc import Sequence

from callguard.models import Finding, Layer, Outcome


def combine_policy_findings(findings: Sequence[Finding]) -> Finding:
    """Return the one Finding that decides a policy's outcome for a call.

    Raises:
        ValueError: if ``findings`` is empty.
    """
    if not findings:
        raise ValueError("a policy needs at least one finding to combine")
    for f in findings:
        if f.layer != Layer.JUDGE and f.outcome == Outcome.VIOLATION:
            return f
    judge_findings = [f for f in findings if f.layer == Layer.JUDGE]
    for outcome in (Outcome.VIOLATION, Outcome.UNVERIFIED, Outcome.PASS):
        for f in judge_findings:
            if f.outcome == outcome:
                return f
    for outcome in (Outcome.UNVERIFIED, Outcome.PASS):
        for f in findings:
            if f.outcome == outcome:
                return f
    return findings[0]  # every finding was N/A
