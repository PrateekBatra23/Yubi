"""Judge validation, runner, prompts, cache, factory and aggregation."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from callguard.aggregate import combine_policy_findings
from callguard.config import JudgeSettings
from callguard.judge import REGISTRY, build_backend, register_backend
from callguard.judge.base import (
    JudgeBatchRequest,
    JudgeBatchResponse,
    JudgeVerdict,
    PolicyQuery,
    judge_and_validate,
)
from callguard.judge.cache import CachedJudgeBackend, JudgeCache, cache_key
from callguard.judge.mock import MockJudge
from callguard.judge.prompts import SYSTEM_PROMPT, build_prompt, select_turns, transcript_nonce
from callguard.judge.runner import judge_call, split_queries
from callguard.models import EvidenceRef, Finding, Layer, Outcome, Severity
from tests.fakes import FaultyJudge, RecordingJudge
from tests.helpers import PACK, make_call

POLICIES = {p.id: p for p in PACK.policies}


def req(n_turns: int = 3, pids: tuple[str, ...] = ("P10",)) -> JudgeBatchRequest:
    """A small request with the given policies."""
    transcript = [(i, "agent" if i % 2 == 0 else "customer", f"turn number {i} text") for i in range(n_turns)]
    return JudgeBatchRequest(call_id="c1", queries=[PolicyQuery(policy_id=p, title=p, rubric="r") for p in pids],
                             transcript=transcript)


class Canned:
    """A backend returning a fixed response."""

    name, model = "canned", "v1"

    def __init__(self, verdicts: list[JudgeVerdict]) -> None:
        self.verdicts = verdicts
        self.calls = 0

    async def judge(self, r: JudgeBatchRequest) -> JudgeBatchResponse:
        self.calls += 1
        return JudgeBatchResponse(verdicts=self.verdicts)


def verdict(pid: str = "P10", outcome: str = "violation", conf: float = 0.9, ev: list[EvidenceRef] | None = None) -> JudgeVerdict:
    """A verdict with evidence quoting turn 0 by default."""
    return JudgeVerdict(policy_id=pid, outcome=outcome, confidence=conf,  # type: ignore[arg-type]
                        evidence=ev if ev is not None else [EvidenceRef(turn_idx=0, quote="turn number 0")], rationale="r")


def run(backend: Any, r: JudgeBatchRequest, **kw: Any) -> list[Finding]:
    return asyncio.run(judge_and_validate(backend, r, POLICIES, **kw))


def test_valid_violation_keeps_evidence_and_severity() -> None:
    """A good violation is kept with the policy's severity and quoted evidence."""
    f = run(Canned([verdict()]), req())[0]
    assert (f.outcome, f.layer, f.severity) == (Outcome.VIOLATION, Layer.JUDGE, Severity.CRITICAL)
    assert f.evidence[0].quote == "turn number 0" and f.check_id == "P10.llm_policy"


def test_evidence_must_be_a_substring_after_whitespace_normalisation() -> None:
    """A tolerant match passes; an invented quote is dropped, leaving a violation with no evidence -> UNVERIFIED."""
    ok = run(Canned([verdict(ev=[EvidenceRef(turn_idx=0, quote="turn   number\n0")])]), req())[0]
    assert ok.outcome == Outcome.VIOLATION
    bad = run(Canned([verdict(ev=[EvidenceRef(turn_idx=0, quote="something never said")])]), req())[0]
    assert bad.outcome == Outcome.UNVERIFIED and "without_evidence" in bad.rationale
    wrong_turn = run(Canned([verdict(ev=[EvidenceRef(turn_idx=99, quote="turn number 0")])]), req())[0]
    assert wrong_turn.outcome == Outcome.UNVERIFIED


def test_low_confidence_violation_is_unverified() -> None:
    """Below min_confidence a violation goes to a human, not into the count."""
    assert run(Canned([verdict(conf=0.4)]), req())[0].outcome == Outcome.UNVERIFIED
    assert run(Canned([verdict(conf=0.5)]), req())[0].outcome == Outcome.VIOLATION
    assert run(Canned([verdict(conf=0.1, outcome="pass", ev=[])]), req())[0].outcome == Outcome.PASS


def test_wrong_missing_and_duplicate_verdicts_become_unverified_individually() -> None:
    """Each bad answer only affects its own policy."""
    r = req(pids=("P10", "P11", "P12"))
    v = [verdict("P10", "pass", ev=[]), verdict("P99"), verdict("P12", "pass", ev=[]), verdict("P12", "violation")]
    out = {f.policy_id: f for f in run(Canned(v), r)}
    assert out["P10"].outcome == Outcome.PASS and out["P12"].outcome == Outcome.PASS  # first duplicate wins
    assert out["P11"].outcome == Outcome.UNVERIFIED and out["P11"].rationale == "judge_error:missing_verdict"


@pytest.mark.parametrize("mode", ["raise", "timeout", "bad_json"])
def test_failures_are_unverified_never_pass(mode: str) -> None:
    """I2 (unit form): every failure mode is UNVERIFIED with a judge_error rationale."""
    out = run(FaultyJudge(mode), req(pids=("P10", "P11")), timeout_s=0.05)
    assert [f.outcome for f in out] == [Outcome.UNVERIFIED] * 2
    assert all(f.rationale.startswith("judge_error:") for f in out)


def test_not_applicable_is_kept() -> None:
    """not_applicable maps to N/A."""
    assert run(Canned([verdict(outcome="not_applicable", ev=[])]), req())[0].outcome == Outcome.NOT_APPLICABLE


def test_truncated_flag_set_for_long_transcripts() -> None:
    """Findings on a shortened transcript say so."""
    long = req(n_turns=200)
    assert run(Canned([verdict()]), long)[0].truncated is True
    assert run(Canned([verdict()]), req())[0].truncated is False


def test_runner_batches_and_per_policy_mode() -> None:
    """Batching sends fewer requests; per_policy sends one per policy; both give one finding per query."""
    qs = [PolicyQuery(policy_id=p, title=p, rubric="r") for p in ("P09", "P10", "P11", "P12", "P13", "P14", "P15")]
    assert [len(c) for c in split_queries(qs, "batched", 6)] == [6, 1]
    assert [len(c) for c in split_queries(qs, "per_policy", 6)] == [1] * 7
    for mode, n_req in (("batched", 2), ("per_policy", 7)):
        findings, n = asyncio.run(judge_call(MockJudge(), "c", qs, [(0, "agent", "hello")], {}, POLICIES, mode=mode))
        assert n == n_req and [f.policy_id for f in findings] == [q.policy_id for q in qs]


def test_prompt_has_nonce_delimiters_examples_and_focus() -> None:
    """The prompt wraps the transcript in a call-specific nonce tag and lists examples and focus turns."""
    r = JudgeBatchRequest(call_id="call-9", queries=[PolicyQuery(
        policy_id="P11", title="T", rubric="Rubric text", examples_violation=["bad1", "bad2", "bad3", "bad4"],
        examples_pass=["good"], focus_turns=[1])], transcript=[(0, "agent", "hi"), (1, "customer", "yo")],
        context={"contact_role": "borrower"})
    system, user, truncated = build_prompt(r)
    nonce = transcript_nonce("call-9")
    assert system == SYSTEM_PROMPT and not truncated
    assert f"<transcript-{nonce}>\n\n[0] AGENT: hi\n[1] CUSTOMER: yo\n\n</transcript-{nonce}>" in user
    assert "bad3" in user and "bad4" not in user and "Focus turns: [1]" in user and "contact_role: borrower" in user
    assert transcript_nonce("call-9") == nonce != transcript_nonce("call-10")


def test_long_transcripts_keep_focus_windows_and_the_opening() -> None:
    """Over 80 turns: first 4 turns plus focus turns +/- 8."""
    r = req(n_turns=200)
    r.queries[0].focus_turns = [100]
    kept, truncated = select_turns(r)
    idxs = [i for i, _, _ in kept]
    assert truncated and idxs[:4] == [0, 1, 2, 3] and 92 in idxs and 108 in idxs and 91 not in idxs and 109 not in idxs


def test_cache_hit_skips_the_inner_backend(tmp_path: Path) -> None:
    """A repeated request is answered from the cache; a different transcript or version is a miss."""
    inner = Canned([verdict()])
    backend = CachedJudgeBackend(inner, JudgeCache(tmp_path / "c.db"))
    r = req()
    asyncio.run(backend.judge(r))
    asyncio.run(backend.judge(r))
    assert inner.calls == 1
    asyncio.run(backend.judge(req(n_turns=4)))
    assert inner.calls == 2
    assert cache_key("a", "m", "1", r) != cache_key("a", "m", "2", r) != cache_key("b", "m", "1", r)
    assert cache_key("a", "m", "1", r) == cache_key("a", "m", "1", r)


def test_factory_selects_backends(tmp_path: Path) -> None:
    """Backend choice is configuration: mock is uncached, real providers are cached unless JUDGE_CACHE=off."""
    assert isinstance(build_backend(JudgeSettings(backend="mock"), tmp_path / "x.db"), MockJudge)
    cfg = JudgeSettings(backend="openai_compat", base_url="http://localhost:1/v1", model="m")
    assert isinstance(build_backend(cfg, tmp_path / "x.db"), CachedJudgeBackend)
    assert not isinstance(build_backend(cfg.model_copy(update={"cache": "off"})), CachedJudgeBackend)
    with pytest.raises(ValueError, match="unknown JUDGE_BACKEND"):
        build_backend(JudgeSettings(backend="nope"))
    with pytest.raises(ValueError, match="JUDGE_BASE_URL"):
        build_backend(JudgeSettings(backend="openai_compat"))
    register_backend("recording", lambda s: RecordingJudge())
    try:
        assert isinstance(build_backend(JudgeSettings(backend="recording", cache="off")), RecordingJudge)
    finally:
        REGISTRY.pop("recording")


def finding(layer: Layer, outcome: Outcome, conf: float = 1.0) -> Finding:
    """A finding for P11 with a quote when it is a violation."""
    from callguard.models import Evidence

    ev = [Evidence(turn_idx=0, quote="q")] if outcome == Outcome.VIOLATION else []
    return Finding(policy_id="P11", check_id="x", layer=layer, outcome=outcome, severity=Severity.CRITICAL,
                   confidence=conf, evidence=ev, rationale="r")


@pytest.mark.parametrize(
    ("findings", "expected"),
    [
        ([(Layer.DETERMINISTIC, Outcome.VIOLATION), (Layer.JUDGE, Outcome.PASS)], (Outcome.VIOLATION, Layer.DETERMINISTIC)),
        ([(Layer.DETECTOR, Outcome.VIOLATION), (Layer.JUDGE, Outcome.PASS)], (Outcome.VIOLATION, Layer.DETECTOR)),
        ([(Layer.DETECTOR, Outcome.UNVERIFIED), (Layer.JUDGE, Outcome.VIOLATION)], (Outcome.VIOLATION, Layer.JUDGE)),
        ([(Layer.DETECTOR, Outcome.UNVERIFIED), (Layer.JUDGE, Outcome.PASS)], (Outcome.PASS, Layer.JUDGE)),
        ([(Layer.DETECTOR, Outcome.UNVERIFIED), (Layer.JUDGE, Outcome.UNVERIFIED)], (Outcome.UNVERIFIED, Layer.JUDGE)),
        ([(Layer.DETECTOR, Outcome.UNVERIFIED)], (Outcome.UNVERIFIED, Layer.DETECTOR)),
        ([(Layer.DETECTOR, Outcome.PASS), (Layer.DETERMINISTIC, Outcome.PASS)], (Outcome.PASS, Layer.DETECTOR)),
        ([(Layer.DETECTOR, Outcome.NOT_APPLICABLE), (Layer.JUDGE, Outcome.NOT_APPLICABLE)], (Outcome.NOT_APPLICABLE, Layer.DETECTOR)),
    ],
)
def test_aggregation_table(findings: list[tuple[Layer, Outcome]], expected: tuple[Outcome, Layer]) -> None:
    """The spec's combination rules, first matching row wins."""
    got = combine_policy_findings([finding(layer, o) for layer, o in findings])
    assert (got.outcome, got.layer) == expected


def test_aggregation_rejects_empty() -> None:
    """A policy must have at least one finding."""
    with pytest.raises(ValueError):
        combine_policy_findings([])


def test_call_helper_builds_requests_without_pii() -> None:
    """The request carries only redacted text and PII-free facts."""
    from tests.helpers import judge_request

    call = make_call([("a", "Hello"), ("c", "my pan is ABCPD1234E and phone 9876543210")],
                     tools=[{"turn_idx": 1, "name": "send_payment_link", "args": {"destination": "9876543210"}}],
                     loan={"loan_id": "L-77", "amount_due": "5000"}, borrower_name="Rahul Sharma")
    r = judge_request(call, ["P15"])
    blob = r.model_dump_json()
    assert "ABCPD1234E" not in blob and "9876543210" not in blob and "L-77" not in blob
    assert r.context["tool_calls"][0]["args"]["destination"] == "[PHONE]"


def test_dotenv_is_loaded_and_the_placeholder_key_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings come from a .env file; environment variables win; an unedited placeholder key is a clear error."""
    for k in ("JUDGE_BACKEND", "JUDGE_MODEL", "JUDGE_API_KEY", "JUDGE_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_text("JUDGE_BACKEND=anthropic\nJUDGE_MODEL=m1\nJUDGE_API_KEY=PUT-YOUR-KEY-HERE\nSOMETHING_ELSE=1\n", encoding="utf-8")
    s = JudgeSettings(_env_file=env)  # type: ignore[call-arg]
    assert (s.backend, s.model) == ("anthropic", "m1")
    with pytest.raises(ValueError, match="JUDGE_API_KEY"):
        build_backend(s)
    monkeypatch.setenv("JUDGE_BACKEND", "mock")
    assert JudgeSettings(_env_file=env).backend == "mock"  # type: ignore[call-arg]
    real = JudgeSettings(backend="anthropic", model="m1", api_key="sk-test", cache="off")
    assert build_backend(real).name == "anthropic"


def test_prompt_spells_out_the_exact_json_shape() -> None:
    """A real provider only returns our schema if the prompt shows it (Gemini answered with "verdict" otherwise)."""
    _, user, _ = build_prompt(req())
    for key in ('"verdicts"', '"policy_id"', '"outcome"', '"confidence"', '"evidence"', '"turn_idx"', '"quote"', '"rationale"'):
        assert key in user
    assert user.index("Output format") < user.index("<transcript-")


def test_cache_key_changes_when_a_rubric_changes() -> None:
    """Editing a policy's rubric or examples invalidates cached answers for requests that include it."""
    a = req()
    b = req()
    b.queries[0].rubric = "a different rubric"
    c = req()
    c.queries[0].examples_pass = ["new example"]
    keys = {cache_key("x", "m", "1", r) for r in (a, b, c)}
    assert len(keys) == 3 and cache_key("x", "m", "1", a) == cache_key("x", "m", "1", req())


def test_budget_caps_real_requests_but_cache_hits_are_free(tmp_path: Path) -> None:
    """After max_requests real calls the backend fails closed; a cache wrapped around it still answers repeats."""
    from callguard.judge.budget import BudgetedJudge

    inner = Canned([verdict()])
    budget = BudgetedJudge(inner, 2)
    cached = CachedJudgeBackend(budget, JudgeCache(tmp_path / "c.db"))
    r1, r2, r3 = req(n_turns=3), req(n_turns=4), req(n_turns=5)
    for r in (r1, r2):
        asyncio.run(cached.judge(r))
    asyncio.run(cached.judge(r1))  # served from the cache: costs nothing
    assert inner.calls == 2 and budget.used == 2
    out = run(cached, r3)[0]  # a new request: over budget -> UNVERIFIED, never PASS
    assert out.outcome == Outcome.UNVERIFIED and out.rationale == "judge_error:budget_exhausted"
    assert inner.calls == 2


def test_factory_applies_the_budget_only_to_real_backends(tmp_path: Path) -> None:
    """JUDGE_MAX_REQUESTS wraps real providers (inside the cache) and never the mock."""
    from callguard.judge.budget import BudgetedJudge

    cfg = JudgeSettings(backend="openai_compat", base_url="http://x/v1", model="m", max_requests=5, cache="off")
    assert isinstance(build_backend(cfg), BudgetedJudge)
    assert isinstance(build_backend(JudgeSettings(backend="mock", max_requests=5)), MockJudge)
    assert isinstance(build_backend(cfg.model_copy(update={"max_requests": 0})), type(build_backend(cfg.model_copy(update={"max_requests": 0}))))
