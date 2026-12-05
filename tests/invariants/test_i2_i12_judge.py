"""Invariants I2 (fail-closed judge) and I12 (a Layer 1/2 violation is never overridden)."""

import asyncio
import math

from hypothesis import given
from hypothesis import strategies as st

from callguard.aggregate import combine_policy_findings
from callguard.checks.base import CheckContext, get_check
from callguard.ingest.loader import load_records
from callguard.judge.base import JudgeBatchRequest, JudgeBatchResponse, JudgeVerdict, judge_and_validate
from callguard.judge.request import build_queries, semantic_policy_ids
from callguard.judge.runner import judge_call
from callguard.models import Evidence, EvidenceRef, Finding, Layer, Outcome, Severity, StateSnapshot
from callguard.redact import redact_call
from tests.fakes import FaultyJudge
from tests.helpers import PACK, ROOT

POLICIES = {p.id: p for p in PACK.policies}
SEMANTIC = semantic_policy_ids(PACK)
TRANSCRIPT = [(0, "agent", "Hello there"), (1, "customer", "Hi"), (2, "agent", "Please pay Rs 5,000")]


@given(
    mode=st.sampled_from(["raise", "timeout", "bad_json"]),
    pids=st.lists(st.sampled_from(SEMANTIC), min_size=1, max_size=10, unique=True),
    batching=st.sampled_from(["batched", "per_policy"]),
    per_request=st.integers(min_value=1, max_value=6),
)
def test_i2_any_judge_failure_is_unverified_never_pass(mode: str, pids: list[str], batching: str, per_request: int) -> None:
    """I2: raising, timing out or returning bad JSON, in batched and per-policy modes, never yields PASS."""
    queries = build_queries(PACK, pids)
    findings, n_requests = asyncio.run(judge_call(
        FaultyJudge(mode), "c-1", queries, TRANSCRIPT, {}, POLICIES, mode=batching, max_per_request=per_request, timeout_s=0.01))
    assert [f.policy_id for f in findings] == pids
    assert all(f.outcome == Outcome.UNVERIFIED and f.rationale.startswith("judge_error:") for f in findings)
    assert n_requests == (len(pids) if batching == "per_policy" else math.ceil(len(pids) / per_request))


verdicts = st.builds(
    JudgeVerdict,
    policy_id=st.sampled_from([*SEMANTIC, "P99"]),
    outcome=st.sampled_from(["pass", "violation", "not_applicable"]),
    confidence=st.floats(min_value=0, max_value=1),
    evidence=st.lists(st.builds(EvidenceRef, turn_idx=st.integers(-1, 4), quote=st.sampled_from(["Hello there", "nope", "Rs 5,000", ""])), max_size=2),
    rationale=st.text(max_size=40),
)


class Scripted:
    """A backend returning an arbitrary (possibly nonsensical) response."""

    name, model = "scripted", "v1"

    def __init__(self, vs: list[JudgeVerdict]) -> None:
        self.vs = vs

    async def judge(self, req: JudgeBatchRequest) -> JudgeBatchResponse:
        return JudgeBatchResponse(verdicts=self.vs)


@given(vs=st.lists(verdicts, max_size=12), pids=st.lists(st.sampled_from(SEMANTIC), min_size=1, max_size=6, unique=True))
def test_i2_malformed_answers_never_become_pass(vs: list[JudgeVerdict], pids: list[str]) -> None:
    """I2: whatever the backend says, a policy only passes when the judge explicitly passed that policy;
    a violation without valid evidence or confidence is UNVERIFIED; a missing answer is UNVERIFIED."""
    req = JudgeBatchRequest(call_id="c", queries=build_queries(PACK, pids), transcript=TRANSCRIPT)
    out = asyncio.run(judge_and_validate(Scripted(vs), req, POLICIES))
    assert [f.policy_id for f in out] == pids
    first = {}
    for v in vs:
        first.setdefault(v.policy_id, v)
    for f in out:
        said = first.get(f.policy_id)
        if said is None:
            assert f.outcome == Outcome.UNVERIFIED
        elif said.outcome == "violation":
            assert f.outcome in (Outcome.VIOLATION, Outcome.UNVERIFIED)
            if f.outcome == Outcome.VIOLATION:
                assert f.evidence and said.confidence >= 0.5
        elif f.outcome == Outcome.PASS:
            assert said.outcome == "pass"


def make_finding(layer: Layer, outcome: Outcome) -> Finding:
    """A P11 finding (violations carry evidence)."""
    ev = [Evidence(turn_idx=0, quote="q")] if outcome == Outcome.VIOLATION else []
    return Finding(policy_id="P11", check_id="x", layer=layer, outcome=outcome, severity=Severity.CRITICAL,
                   confidence=1.0, evidence=ev, rationale="r")


@given(
    hard=st.lists(st.tuples(st.sampled_from([Layer.DETERMINISTIC, Layer.DETECTOR]), st.sampled_from(list(Outcome))), max_size=3),
    judge=st.lists(st.sampled_from(list(Outcome)), min_size=1, max_size=3),
    pos=st.integers(min_value=0, max_value=3),
)
def test_i12_layer_1_2_violation_survives_any_judge_answer(hard: list[tuple[Layer, Outcome]], judge: list[Outcome], pos: int) -> None:
    """I12: with a Layer 1 or 2 violation present, the final finding is a violation from that layer."""
    fs = [make_finding(layer, o) for layer, o in hard] + [make_finding(Layer.DETECTOR, Outcome.VIOLATION)]
    fs[pos:pos] = [make_finding(Layer.JUDGE, o) for o in judge]
    final = combine_policy_findings(fs)
    assert final.outcome == Outcome.VIOLATION and final.layer != Layer.JUDGE


def test_i12_on_real_calls_with_a_judge_forced_to_pass() -> None:
    """I12 end to end: on 150 sample calls, every policy with a Layer 1/2 violation stays a violation
    after a judge that says PASS for every policy is added."""
    records = load_records(ROOT / "data" / "sample" / "calls.jsonl").records[:150]
    checked = 0
    for rec in records:
        red = redact_call(rec, PACK.lender)
        for pol in PACK.policies:
            hard = []
            for spec in pol.checks:
                if spec.check.startswith("semantic."):
                    continue
                ctx = CheckContext(call=rec, redacted_turns=red, state=StateSnapshot(), params=spec.params, policy=pol, lender=PACK.lender)
                hard += get_check(spec.check)().run(ctx).findings
            forced = Finding(policy_id=pol.id, check_id=f"{pol.id}.llm_policy", layer=Layer.JUDGE, outcome=Outcome.PASS,
                             severity=pol.severity, confidence=1.0, rationale="forced pass")
            had_violation = any(f.outcome == Outcome.VIOLATION for f in hard)
            final = combine_policy_findings([*hard, forced] if hard else [forced])
            if had_violation:
                checked += 1
                assert final.outcome == Outcome.VIOLATION and final.layer != Layer.JUDGE
    assert checked > 20
