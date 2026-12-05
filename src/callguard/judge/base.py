"""Judge protocol, request/response models, and fail-closed validation (Layer 3).

The actual LLM call lives in each backend's ``judge()``; :func:`judge_and_validate` is the single
place that turns a backend's response (or failure) into one :class:`~callguard.models.Finding` per
requested policy, so every backend gets the same fail-closed guarantees (invariant I2: a judge
failure is always UNVERIFIED, never PASS).
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from callguard.models import Evidence, EvidenceRef, Finding, Layer, Outcome, PolicySpec

RATIONALE_MAX = 300
DEFAULT_MIN_CONFIDENCE = 0.5
DEFAULT_TIMEOUT_S = 20.0


class PolicyQuery(BaseModel):
    """One policy for the judge to evaluate."""

    policy_id: str
    title: str
    rubric: str
    examples_violation: list[str] = []
    examples_pass: list[str] = []
    focus_turns: list[int] = []


class JudgeBatchRequest(BaseModel):
    """One request per call (split by the caller if more than ``max_policies_per_request`` queries)."""

    call_id: str
    queries: list[PolicyQuery]
    transcript: list[tuple[int, str, str]]  # (turn_idx, speaker, REDACTED text)
    context: dict[str, Any] = {}


class JudgeVerdict(BaseModel):
    """One element of the JSON the LLM returns."""

    policy_id: str
    outcome: Literal["pass", "violation", "not_applicable"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[EvidenceRef] = []
    rationale: str = Field(max_length=RATIONALE_MAX)


class JudgeBatchResponse(BaseModel):
    """The exact JSON the LLM must return."""

    verdicts: list[JudgeVerdict]


class JudgeBackend(Protocol):
    """A provider-agnostic Layer 3 judge. Raising ``JudgeError`` (or any exception, or timing out)
    is treated as an unrecoverable failure by :func:`judge_and_validate` -- never as a pass.
    """

    name: str
    model: str

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        """Evaluate every query in ``req`` and return one verdict per policy."""
        ...


class JudgeError(Exception):
    """A backend's own unrecoverable failure: ``kind`` is a short machine-readable tag."""

    def __init__(self, kind: str, detail: str = "") -> None:
        self.kind = kind
        super().__init__(f"{kind}: {detail}" if detail else kind)


_OUTCOME = {"pass": Outcome.PASS, "violation": Outcome.VIOLATION, "not_applicable": Outcome.NOT_APPLICABLE}
_WS = re.compile(r"\s+")


def _norm_ws(s: str) -> str:
    """Collapse whitespace for a tolerant substring comparison."""
    return _WS.sub(" ", s).strip()


def _error_finding(policy_id: str, pol: PolicySpec, kind: str) -> Finding:
    """An UNVERIFIED finding for a query the judge could not answer."""
    return Finding(
        policy_id=policy_id, check_id=f"{policy_id}.llm_policy", layer=Layer.JUDGE,
        outcome=Outcome.UNVERIFIED, severity=pol.severity, confidence=0.0, evidence=[],
        rationale=f"judge_error:{kind}",
    )


async def judge_and_validate(
    backend: JudgeBackend,
    req: JudgeBatchRequest,
    policies: dict[str, PolicySpec],
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> list[Finding]:
    """Call ``backend.judge(req)`` and return one Finding per query in ``req.queries``.

    Fail-closed: a timeout, an exception, a missing or wrong-policy verdict, a violation with no
    matching evidence, or a violation below ``min_confidence`` all become UNVERIFIED. Never PASS.
    """
    from callguard.judge.prompts import select_turns

    turn_text = {idx: text for idx, _, text in req.transcript}
    truncated = select_turns(req)[1]
    error: str | None = None
    resp: JudgeBatchResponse | None = None
    try:
        resp = await asyncio.wait_for(backend.judge(req), timeout=timeout_s)
    except TimeoutError:
        error = "timeout"
    except JudgeError as exc:
        error = exc.kind
    except Exception as exc:  # noqa: BLE001 - any backend failure is fail-closed, never PASS
        error = type(exc).__name__

    wanted = {q.policy_id for q in req.queries}
    by_policy: dict[str, JudgeVerdict] = {}
    if resp is not None:
        for raw_verdict in resp.verdicts:
            if raw_verdict.policy_id in wanted and raw_verdict.policy_id not in by_policy:
                by_policy[raw_verdict.policy_id] = raw_verdict

    findings: list[Finding] = []
    for q in req.queries:
        pol = policies[q.policy_id]
        if error is not None:
            findings.append(_error_finding(q.policy_id, pol, error))
            continue
        v = by_policy.get(q.policy_id)
        if v is None:
            findings.append(_error_finding(q.policy_id, pol, "missing_verdict"))
            continue
        outcome = _OUTCOME[v.outcome]
        evidence = [
            Evidence(turn_idx=e.turn_idx, quote=e.quote)
            for e in v.evidence
            if e.turn_idx in turn_text and _norm_ws(e.quote) in _norm_ws(turn_text[e.turn_idx])
        ]
        rationale = v.rationale
        confidence = v.confidence
        if outcome == Outcome.VIOLATION and not evidence:
            outcome, rationale = Outcome.UNVERIFIED, "judge_error:violation_without_evidence"
        elif outcome == Outcome.VIOLATION and confidence < min_confidence:
            outcome, rationale = Outcome.UNVERIFIED, f"judge_error:low_confidence({confidence:.2f})"
        findings.append(Finding(
            policy_id=q.policy_id, check_id=f"{q.policy_id}.llm_policy", layer=Layer.JUDGE,
            outcome=outcome, severity=pol.severity, confidence=confidence, evidence=evidence,
            rationale=rationale[:RATIONALE_MAX], truncated=truncated,
        ))
    return findings
