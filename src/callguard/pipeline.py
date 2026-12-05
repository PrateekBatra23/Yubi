"""The audit pipeline: Layers 1-2 synchronously per call, Layer 3 asynchronously, fail-closed.

Per call: redact -> Layer 1 and 2 checks against the borrower snapshot -> commit state -> decide
which semantic policies go to the judge (every_call policies, Layer 2 triggers, sampler) -> judge
-> combine findings per policy -> score and route -> write.  A judge failure is UNVERIFIED, never
PASS.  A call that arrives after later calls of the same borrower re-runs those later calls so P02
and P03 do not depend on arrival order.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from callguard.aggregate import combine_policy_findings
from callguard.checks.base import Check, CheckContext, get_check
from callguard.judge.base import JudgeBackend, PolicyQuery
from callguard.judge.prompts import PROMPT_VERSION
from callguard.judge.request import SEMANTIC_CHECK, build_queries, build_request
from callguard.judge.runner import judge_call
from callguard.models import (
    CallRecord,
    CallVerdict,
    DetectedRequests,
    Finding,
    Layer,
    Outcome,
    PolicyPack,
    PolicySpec,
    RunSummary,
    StateSnapshot,
    Trigger,
)
from callguard.redact import redact_call
from callguard.scoring import call_status, risk_score, route_call
from callguard.sinks import AlertSink, SQLiteVerdictSink
from callguard.state.base import BorrowerStateStore

NON_RETRYABLE_JUDGE_ERRORS = ("judge_error:low_confidence", "judge_error:violation_without_evidence")
FAR_FUTURE = datetime.max.replace(tzinfo=UTC)


class CallSampler(Protocol):
    """What the pipeline needs from a sampler (see :class:`callguard.sampling.StratifiedSampler`)."""

    def prepare(self, eligible: Iterable[CallRecord]) -> None: ...
    def select_for_judge(self, call: CallRecord) -> bool: ...
    def select_for_qa(self, call: CallRecord) -> bool: ...


@dataclass
class Phase1:
    """Everything Layers 1-2 learned about one call."""

    call: CallRecord
    redacted: list[str]
    key: str
    findings: dict[str, list[Finding]] = field(default_factory=dict)
    triggers: dict[str, list[Trigger]] = field(default_factory=dict)
    gate: dict[str, list[int] | None] = field(default_factory=dict)  # semantic policy -> focus turns, None = gated off
    wellbeing: bool = False
    requests: DetectedRequests = field(default_factory=DetectedRequests)
    ms: dict[str, float] = field(default_factory=lambda: {"layer1": 0.0, "layer2": 0.0})
    started: float = 0.0
    judge_ms: float = 0.0
    p1_ms: float = 0.0  # time spent in Layers 1-2 including redaction and the state commit

    @property
    def hard_violation(self) -> bool:
        """A Layer 1 or 2 violation exists."""
        return any(f.outcome == Outcome.VIOLATION for fs in self.findings.values() for f in fs)

    @property
    def triggered(self) -> bool:
        """Any Layer 2 (or Layer 1) trigger fired."""
        return any(self.triggers.values())


def sort_key(call: CallRecord) -> tuple[str, datetime, str]:
    """Processing order: (borrower_id, started_at, call_id)."""
    return (call.borrower_id or "", call.started_at or FAR_FUTURE, call.call_id)


class Pipeline:
    """Audits calls and writes verdicts. ``judge=None`` disables Layer 3 (every_call policies are then UNVERIFIED)."""

    def __init__(self, policies: PolicyPack, store: BorrowerStateStore, judge: JudgeBackend | None,
                 sampler: CallSampler, sink: SQLiteVerdictSink, judge_concurrency: int = 16,
                 judge_mode: str = "batched", max_policies_per_request: int = 6, min_confidence: float = 0.5,
                 judge_timeout_s: float = 20.0, alerts: AlertSink | None = None) -> None:
        self.pack, self.store, self.judge, self.sampler, self.sink = policies, store, judge, sampler, sink
        self.alerts = alerts or AlertSink(None)
        self.concurrency = judge_concurrency
        self.judge_mode, self.max_per_request = judge_mode, max_policies_per_request
        self.min_confidence, self.judge_timeout_s = min_confidence, judge_timeout_s
        self._pack_digest = hashlib.sha256(policies.model_dump_json().encode("utf-8")).hexdigest()[:16]
        self.enabled = [p for p in policies.policies if p.enabled]
        self.by_id: dict[str, PolicySpec] = {p.id: p for p in self.enabled}
        self.semantic_ids = [p.id for p in self.enabled if any(c.check == SEMANTIC_CHECK for c in p.checks)]
        self._checks: dict[str, Check] = {
            c.check: get_check(c.check)() for p in self.enabled for c in p.checks}
        self._calls: dict[str, CallRecord] = {}
        self.summary = RunSummary()
        self.latencies_ms: list[float] = []
        self.layer_samples: dict[str, list[float]] = {"layer1": [], "layer2": [], "layer3": []}
        self.completed: dict[str, float] = {}  # call_id -> perf_counter at verdict time (replay latency)

    # ------------------------------------------------------------------ keys
    def idempotency_key(self, call: CallRecord) -> str:
        """sha256 over the call content, pack version and content digest, judge backend, model and prompt version.

        The content digest means editing a policy (a threshold, a rubric) without bumping the version still
        re-audits earlier calls instead of silently keeping stale verdicts.
        """
        parts = [call.model_dump_json(), self.pack.version, self._pack_digest, self.judge.name if self.judge else "none",
                 self.judge.model if self.judge else "none", PROMPT_VERSION]
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()

    # --------------------------------------------------------------- phase 1
    def phase1(self, call: CallRecord) -> Phase1:
        """Layers 1 and 2 for one call, then commit it to the state store."""
        st = Phase1(call=call, redacted=redact_call(call, self.pack.lender), key=self.idempotency_key(call),
                    started=time.perf_counter())
        snap = (self.store.snapshot(call.borrower_id, call.started_at, call.call_id)
                if call.borrower_id and call.started_at else StateSnapshot())
        windows = list(st.requests.dnc_windows)
        for pol in self.enabled:
            for spec in pol.checks:
                if spec.check.startswith("semantic."):
                    continue
                chk = self._checks[spec.check]
                ctx = CheckContext(call=call, redacted_turns=st.redacted, state=snap, params=spec.params, policy=pol,
                                   lender=self.pack.lender, timezone_default=self.pack.timezone_default)
                t0 = time.perf_counter()
                res = chk.run(ctx)
                st.ms["layer1" if chk.layer == Layer.DETERMINISTIC else "layer2"] += (time.perf_counter() - t0) * 1000
                st.findings.setdefault(pol.id, []).extend(res.findings)
                for trig in res.triggers:
                    st.triggers.setdefault(trig.policy_id, []).append(trig)
                if "wellbeing" in res.flags:
                    st.wellbeing = True
                windows.extend(res.requests.dnc_windows)
        for pid in self.semantic_ids:
            pol = self.by_id[pid]
            spec = next(c for c in pol.checks if c.check == SEMANTIC_CHECK)
            if not spec.params.get("trigger_lexicons"):
                st.gate[pid] = []  # judged on every call, on a trigger, or by the sampler: no gating lexicon to scan
                continue
            ctx = CheckContext(call=call, redacted_turns=st.redacted, state=snap, params=spec.params, policy=pol,
                               lender=self.pack.lender, timezone_default=self.pack.timezone_default)
            res = self._checks[SEMANTIC_CHECK].run(ctx)
            off = res.findings[0].outcome == Outcome.NOT_APPLICABLE
            st.gate[pid] = None if off else (res.triggers[0].turn_idxs if res.triggers else [])
        st.requests = DetectedRequests(dnc_windows=windows)
        self.store.commit(call, st.requests)
        self._early_alerts(st)
        st.p1_ms = (time.perf_counter() - st.started) * 1000
        return st

    def _early_alerts(self, st: Phase1) -> None:
        """Alert immediately for a Layer 1/2 violation of an alert policy or a wellbeing flag."""
        hard = [pid for pid, fs in st.findings.items()
                if self.by_id[pid].alert and any(f.outcome == Outcome.VIOLATION for f in fs)]
        if hard:
            self.alerts.alert(st.call.call_id, "alert_policy_violation", hard)
        if st.wellbeing:
            self.alerts.alert(st.call.call_id, "wellbeing", [])

    # --------------------------------------------------------------- phase 2
    def judge_plan(self, st: Phase1, sampled: bool) -> list[str]:
        """Semantic policies to send to the judge for this call."""
        out = []
        for pid in self.semantic_ids:
            pol = self.by_id[pid]
            gate = st.gate[pid]
            spec = next(c for c in pol.checks if c.check == SEMANTIC_CHECK)
            gated = bool(spec.params.get("trigger_lexicons"))
            if gate is None:
                continue  # gating lexicon did not fire: the policy does not apply to this call
            if (pol.judge_scope == "every_call" or sampled or st.triggers.get(pid) or gated):
                out.append(pid)
        return out

    async def _judge(self, st: Phase1, pids: list[str], sem: asyncio.Semaphore) -> dict[str, list[Finding]]:
        """Run the judge for ``pids`` (bounded concurrency); returns findings by policy."""
        if not pids or self.judge is None:
            return {}
        focus = {pid: sorted({i for t in st.triggers.get(pid, []) for i in t.turn_idxs} | set(st.gate.get(pid) or []))
                 for pid in pids}
        queries: list[PolicyQuery] = build_queries(self.pack, pids, focus)
        req = build_request(st.call, st.redacted, queries, self.pack)
        async with sem:
            t0 = time.perf_counter()  # processing time only, not the wait for a free judge slot
            findings, n = await judge_call(
                self.judge, st.call.call_id, queries, req.transcript, req.context, self.by_id,
                mode=self.judge_mode, max_per_request=self.max_per_request, min_confidence=self.min_confidence,
                timeout_s=self.judge_timeout_s)
            st.judge_ms = (time.perf_counter() - t0) * 1000
        self.summary.judge_requests += n
        self.summary.judge_errors += sum(1 for f in findings if f.rationale.startswith("judge_error:"))
        out: dict[str, list[Finding]] = {}
        for f in findings:
            out.setdefault(f.policy_id, []).append(f)
        return out

    # --------------------------------------------------------------- phase 3
    def finalize(self, st: Phase1, judged: dict[str, list[Finding]], judge_ran: bool, sampled: bool,
                 qa: bool) -> CallVerdict:
        """Combine findings per policy, score, route and build the verdict."""
        finals: list[Finding] = []
        for pol in self.enabled:
            fs = list(st.findings.get(pol.id, [])) + judged.get(pol.id, [])
            has_judge = bool(judged.get(pol.id))
            needs_judge = pol.id in self.semantic_ids and st.gate.get(pol.id) is not None and (
                pol.judge_scope == "every_call" or bool(st.triggers.get(pol.id)))
            if needs_judge and not has_judge:
                fs.append(Finding(
                    policy_id=pol.id, check_id=f"{pol.id}.llm_policy", layer=Layer.JUDGE, outcome=Outcome.UNVERIFIED,
                    severity=pol.severity, confidence=0.0,
                    rationale="judge_error:not_run" if self.judge is None else "judge_error:not_selected"))
            if not fs:
                fs.append(Finding(policy_id=pol.id, check_id=f"{pol.id}.none", layer=Layer.DETERMINISTIC,
                                  outcome=Outcome.NOT_APPLICABLE, severity=pol.severity, confidence=1.0,
                                  rationale="no check applies to this call"))
            final = combine_policy_findings(fs)
            layers = ",".join(str(int(x)) for x in sorted({f.layer for f in fs}))
            finals.append(final.model_copy(update={"rationale": f"{final.rationale} [layers {layers}]"}))
        layers_run = [Layer.DETERMINISTIC, Layer.DETECTOR] + ([Layer.JUDGE] if judge_ran else [])
        retryable = any(f.layer == Layer.JUDGE and f.outcome == Outcome.UNVERIFIED
                        and f.rationale.startswith("judge_error:") and not f.rationale.startswith(NON_RETRYABLE_JUDGE_ERRORS)
                        and "not_selected" not in f.rationale for f in finals)
        return CallVerdict(
            call_id=st.call.call_id, idempotency_key=st.key, policy_pack_version=self.pack.version,
            status=call_status(finals), risk_score=risk_score(finals, self.pack.severity_weights),
            route=route_call(finals, self.by_id, st.wellbeing, qa), wellbeing_flag=st.wellbeing, findings=finals,
            layers_run=layers_run, judge_backend=self.judge.name if (self.judge and judge_ran) else None,
            sampled=sampled or qa, retryable=retryable, processed_at=datetime.now(UTC),
            latency_ms=st.p1_ms + st.judge_ms)  # processing time, independent of batch size and queueing

    def _record(self, v: CallVerdict, st: Phase1, replace: bool = False) -> None:
        """Write a verdict, update counters and raise ALERT entries."""
        if replace:
            self.sink.replace(v)
            wrote = True
        else:
            wrote = self.sink.write(v)
        if wrote:
            self.summary.verdicts_written += 1
        for k, ms in st.ms.items():
            self.summary.layer_latency_ms[k] = self.summary.layer_latency_ms.get(k, 0.0) + ms
            self.layer_samples[k].append(ms)
        if st.judge_ms:
            self.summary.layer_latency_ms["layer3"] = self.summary.layer_latency_ms.get("layer3", 0.0) + st.judge_ms
            self.layer_samples["layer3"].append(st.judge_ms)
        self.latencies_ms.append(v.latency_ms)
        self.completed[v.call_id] = time.perf_counter()
        if v.route.value == "alert":
            self.alerts.alert(v.call_id, "routed_alert", [f.policy_id for f in v.findings
                                                           if f.outcome == Outcome.VIOLATION], v.risk_score)

    # ----------------------------------------------------------------- runs
    async def run(self, records: Iterable[CallRecord]) -> RunSummary:
        """Batch mode: phase 1 in (borrower, start, call_id) order, then phase 2 with bounded concurrency."""
        calls = sorted(records, key=sort_key)
        self.summary.input_records += len(calls)
        self.summary.valid += len(calls)
        todo: list[Phase1] = []
        for c in calls:
            self._calls[c.call_id] = c
            key = self.idempotency_key(c)
            if self.sink.has_final(key):
                self.summary.skipped_duplicates += 1
                continue
            if self.sink.has_any(key):
                self.summary.retried += 1
            todo.append(self.phase1(c))
        self.sampler.prepare([s.call for s in todo if not s.hard_violation and not s.triggered])
        sem = asyncio.Semaphore(self.concurrency)

        async def one(st: Phase1) -> None:
            eligible = not st.hard_violation and not st.triggered
            sampled = eligible and self.sampler.select_for_judge(st.call)
            qa = eligible and self.sampler.select_for_qa(st.call)
            pids = self.judge_plan(st, sampled) if self.judge else []
            judged = await self._judge(st, pids, sem)
            self._record(self.finalize(st, judged, bool(pids) and self.judge is not None, sampled, qa), st)

        await asyncio.gather(*(one(s) for s in todo))
        return self.summary

    async def process_one(self, call: CallRecord, sem: asyncio.Semaphore | None = None, replace: bool = False
                          ) -> CallVerdict:
        """Streaming mode: audit one arriving call end to end and return its verdict."""
        sem = sem or asyncio.Semaphore(self.concurrency)
        self._calls[call.call_id] = call
        key = self.idempotency_key(call)
        if not replace and self.sink.has_final(key):
            self.summary.skipped_duplicates += 1
            return next(v for v in self.sink.all_verdicts() if v.call_id == call.call_id)
        if self.sink.has_any(key) and not replace:
            self.summary.retried += 1
        st = self.phase1(call)
        eligible = not st.hard_violation and not st.triggered
        sampled = eligible and self.sampler.select_for_judge(call)
        qa = eligible and self.sampler.select_for_qa(call)
        pids = self.judge_plan(st, sampled) if self.judge else []
        judged = await self._judge(st, pids, sem)
        v = self.finalize(st, judged, bool(pids) and self.judge is not None, sampled, qa)
        self._record(v, st, replace=replace)
        return v

    async def run_stream(self, records: AsyncIterator[CallRecord]) -> RunSummary:
        """Replay mode: the same two phases for each arriving call, with late-arrival re-runs."""
        sem = asyncio.Semaphore(self.concurrency)
        async for call in records:
            self.summary.input_records += 1
            self.summary.valid += 1
            await self.process_one(call, sem)
            if call.borrower_id and call.started_at:
                for later_id in self.store.later_calls(call.borrower_id, call.started_at, call.call_id):
                    later = self._calls.get(later_id)
                    if later is not None:
                        self.summary.late_reruns += 1
                        await self.process_one(later, sem, replace=True)
        return self.summary
