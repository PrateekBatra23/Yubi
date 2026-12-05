"""All CallGuard data contracts and supporting types.

Input models are lenient by default (``extra="ignore"``). Passing
``context={"strict": True}`` to ``model_validate`` switches every nested model to
strict behaviour: unknown keys, naive datetimes and wrongly typed tool arguments are
rejected. Output models are always strict.
"""

from __future__ import annotations

import datetime as _dt
from datetime import datetime, time
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

# --------------------------------------------------------------------------- helpers


def is_strict(info: ValidationInfo) -> bool:
    """Return True when validation was started with ``context={"strict": True}``."""
    ctx = info.context
    return isinstance(ctx, dict) and bool(ctx.get("strict"))


class _InModel(BaseModel):
    """Base for input models: frozen, lenient unless the strict context flag is set."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _reject_unknown_keys_in_strict(cls, data: Any, info: ValidationInfo) -> Any:
        """In strict mode, unknown keys are an error."""
        if is_strict(info) and isinstance(data, dict):
            extra = sorted(set(data) - set(cls.model_fields))
            if extra:
                raise ValueError(f"unknown fields in strict mode: {extra}")
        return data


class _OutModel(BaseModel):
    """Base for output and configuration models: unknown keys are always an error."""

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- input models


class Speaker(StrEnum):
    """Who spoke a turn."""

    AGENT = "agent"
    CUSTOMER = "customer"
    UNKNOWN = "unknown"


class Turn(_InModel):
    """One speaker turn."""

    idx: int
    speaker: Speaker
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    asr_confidence: float | None = Field(default=None, ge=0, le=1)


class ToolName(StrEnum):
    """Agent tools CallGuard knows about."""

    VERIFY_IDENTITY = "verify_identity"
    OFFER_SETTLEMENT = "offer_settlement"
    RECORD_PTP = "record_ptp"
    TRANSFER_TO_HUMAN = "transfer_to_human"
    SEND_PAYMENT_LINK = "send_payment_link"
    LOOKUP_ACCOUNT = "lookup_account"
    LOG_DISPUTE = "log_dispute"
    OTHER = "other"


class VerifyIdentityArgs(_InModel):
    """Arguments of verify_identity. An OTP-based method is not valid."""

    method: Literal["dob", "loan_last4", "registered_pincode", "other"] | None = None


class OfferSettlementArgs(_InModel):
    """Arguments of offer_settlement."""

    amount: Decimal | None = None
    waive_fees: bool = False
    valid_until: _dt.date | None = None


class RecordPtpArgs(_InModel):
    """Arguments of record_ptp."""

    amount: Decimal | None = None
    date: _dt.date | None = None


class SendPaymentLinkArgs(_InModel):
    """Arguments of send_payment_link."""

    amount: Decimal | None = None
    channel: Literal["sms", "whatsapp", "email"] | None = None
    destination: str | None = None
    url: str | None = None
    upi_id: str | None = None


class LogDisputeArgs(_InModel):
    """Arguments of log_dispute."""

    reason: str | None = None


class TransferArgs(_InModel):
    """Arguments of transfer_to_human."""

    reason: str | None = None


class NoArgs(_InModel):
    """Tools without arguments (lookup_account, other)."""


TOOL_ARGS: dict[ToolName, type[_InModel]] = {
    ToolName.VERIFY_IDENTITY: VerifyIdentityArgs,
    ToolName.OFFER_SETTLEMENT: OfferSettlementArgs,
    ToolName.RECORD_PTP: RecordPtpArgs,
    ToolName.SEND_PAYMENT_LINK: SendPaymentLinkArgs,
    ToolName.LOG_DISPUTE: LogDisputeArgs,
    ToolName.TRANSFER_TO_HUMAN: TransferArgs,
    ToolName.LOOKUP_ACCOUNT: NoArgs,
    ToolName.OTHER: NoArgs,
}


class ToolCall(_InModel):
    """An agent tool invocation."""

    turn_idx: int  # turn after which the tool was invoked
    name: ToolName
    args: dict[str, Any] = {}
    result: dict[str, Any] = {}  # failures carry {"error": "<code>"}

    @model_validator(mode="before")
    @classmethod
    def _map_unknown_tool(cls, data: Any, info: ValidationInfo) -> Any:
        """Unknown tool names map to OTHER in lenient mode."""
        if isinstance(data, dict) and not is_strict(info):
            known = {t.value for t in ToolName}
            name = data.get("name")
            if isinstance(name, str) and name not in known:
                data = {**data, "name": ToolName.OTHER.value}
        return data

    @model_validator(mode="after")
    def _validate_args_in_strict(self, info: ValidationInfo) -> ToolCall:
        """Strict mode validates args against the per-tool schema."""
        if is_strict(info):
            TOOL_ARGS[self.name].model_validate(self.args, context={"strict": True})
        return self


class LoanSnapshot(_InModel):
    """Loan account snapshot: the source of truth for amounts and limits."""

    loan_id: str | None = None
    currency: str = "INR"
    amount_due: Decimal | None = None
    emi_amount: Decimal | None = None
    due_date: _dt.date | None = None
    late_fee: Decimal = Decimal(0)
    dpd: int | None = None
    max_settlement_discount_pct: Decimal = Decimal(0)
    waiver_allowed: bool = False


class TimeWindow(_InModel):
    """A daily time window; ``end`` earlier than ``start`` wraps past midnight."""

    start: time
    end: time
    days: list[int] = [0, 1, 2, 3, 4, 5, 6]  # 0 = Monday

    @model_validator(mode="after")
    def _days_valid(self) -> TimeWindow:
        """Weekday numbers must be 0..6."""
        if any(d < 0 or d > 6 for d in self.days):
            raise ValueError("days must be in 0..6")
        return self


class ConsentFlags(_InModel):
    """Consent and authorisation flags attached to the call."""

    recording_consent_obtained: bool | None = None
    outside_hours_authorised_until: datetime | None = None
    do_not_call_windows: list[TimeWindow] = []


class CallRecord(_InModel):
    """One completed call. Only ``call_id`` and ``turns`` are required."""

    schema_version: Literal["1.0"] = "1.0"
    call_id: str
    turns: list[Turn]
    agent_id: str = "unknown"
    agent_version: str = "unknown"
    lender_id: str = "unknown"
    borrower_id: str | None = None
    borrower_name: str | None = None  # exact-match redaction only, never logged
    contact_role: Literal["borrower", "guarantor", "unknown"] = "unknown"
    direction: Literal["outbound", "inbound"] = "outbound"
    purpose: Literal["collection", "reminder", "service", "promotional", "unknown"] = "unknown"
    caller_cli: str | None = None
    borrower_tz: str = "Asia/Kolkata"
    started_at: datetime | None = None
    ended_at: datetime | None = None
    language: Literal["en", "hi", "hinglish", "mixed"] = "mixed"
    loan: LoanSnapshot = LoanSnapshot()
    consent: ConsentFlags = ConsentFlags()
    tool_calls: list[ToolCall] = []
    audio_uri: str | None = None
    warnings: list[str] = []  # lenient-ingest notes, e.g. naive timestamps assumed local

    @model_validator(mode="before")
    @classmethod
    def _normalise_times(cls, data: Any, info: ValidationInfo) -> Any:
        """Parse ISO strings; reject naive datetimes in strict mode, localise them otherwise."""
        if not isinstance(data, dict):
            return data
        strict = is_strict(info)
        out = dict(data)
        tzname = out.get("borrower_tz") or "Asia/Kolkata"
        warnings = list(out.get("warnings") or [])
        for key in ("started_at", "ended_at"):
            value = out.get(key)
            if isinstance(value, str):
                try:
                    value = datetime.fromisoformat(value)
                except ValueError:
                    continue  # pydantic reports the bad value
            if isinstance(value, datetime) and value.tzinfo is None:
                if strict:
                    raise ValueError(f"{key} is a naive datetime")
                try:
                    value = value.replace(tzinfo=ZoneInfo(str(tzname)))
                except (KeyError, ValueError, OSError) as exc:
                    raise ValueError(f"unknown timezone {tzname!r}") from exc
                warnings.append(f"{key} was naive; assumed {tzname}")
            if value is not None:
                out[key] = value
        if warnings:
            out["warnings"] = warnings
        return out

    @model_validator(mode="after")
    def _structure_valid(self) -> CallRecord:
        """Turn indices are 0..n-1 in order; tool calls reference real turns; times ordered."""
        for pos, turn in enumerate(self.turns):
            if turn.idx != pos:
                raise ValueError(f"turn idx must be contiguous from 0; got {turn.idx} at position {pos}")
        n = len(self.turns)
        for tc in self.tool_calls:
            if tc.turn_idx < 0 or tc.turn_idx >= n:
                raise ValueError(f"tool call turn_idx {tc.turn_idx} does not exist")
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValueError("ended_at is before started_at")
        return self


# --------------------------------------------------------------------------- output models


class Severity(StrEnum):
    """Policy severity."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Outcome(StrEnum):
    """Outcome of a finding."""

    PASS = "pass"
    VIOLATION = "violation"
    UNVERIFIED = "unverified"
    NOT_APPLICABLE = "n/a"


class Layer(IntEnum):
    """Cascade layer."""

    DETERMINISTIC = 1
    DETECTOR = 2
    JUDGE = 3


class Evidence(_OutModel):
    """A redacted quote (or metadata field) backing a finding."""

    turn_idx: int | None
    quote: str
    field: str | None = None


class Finding(_OutModel):
    """One check's (or the aggregated) result for one policy."""

    policy_id: str
    check_id: str
    layer: Layer
    outcome: Outcome
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence] = []
    rationale: str
    truncated: bool = False

    @model_validator(mode="after")
    def _violation_needs_evidence(self) -> Finding:
        """A VIOLATION must carry at least one evidence item."""
        if self.outcome == Outcome.VIOLATION and not self.evidence:
            raise ValueError("a violation requires evidence")
        return self


class Trigger(_OutModel):
    """Layer 2 request for Layer 3 review."""

    policy_id: str
    reason: str
    turn_idxs: list[int]


class Route(StrEnum):
    """Routing decision."""

    AUTO_PASS = "auto_pass"
    SAMPLE = "sample"
    HUMAN_REVIEW = "human_review"
    ALERT = "alert"


class CallVerdict(_OutModel):
    """Final verdict for one call."""

    call_id: str
    idempotency_key: str
    policy_pack_version: str
    status: Literal["compliant", "violation", "unverified"]
    risk_score: float = Field(ge=0, le=100)
    route: Route
    wellbeing_flag: bool = False
    findings: list[Finding]
    layers_run: list[Layer]
    judge_backend: str | None
    sampled: bool = False
    retryable: bool = False
    processed_at: datetime  # excluded from determinism comparisons
    latency_ms: float  # excluded from determinism comparisons


# --------------------------------------------------------------------------- supporting types


class StateSnapshot(_OutModel):
    """Borrower history strictly before the current call."""

    prior_call_starts: list[datetime] = []  # sorted ascending
    dnc_windows: list[TimeWindow] = []


class DetectedRequests(_OutModel):
    """Requests detected in a call, written to state after evaluation."""

    dnc_windows: list[TimeWindow] = []


class CheckResult(_OutModel):
    """What a check returns."""

    findings: list[Finding] = []
    triggers: list[Trigger] = []
    requests: DetectedRequests = DetectedRequests()  # do-not-call windows found in this call
    flags: list[str] = []  # e.g. "wellbeing" (forces ALERT routing)


class CheckSpec(_OutModel):
    """One check entry in a policy."""

    check: str
    params: dict[str, Any] = {}


class PolicySpec(_OutModel):
    """One policy from the policy pack."""

    id: str
    title: str
    source: str = ""
    basis: Literal["regulation", "interpretation", "guidance", "business", "engineering"]
    severity: Severity
    enabled: bool = True
    alert: bool = False
    applies_to: dict[str, list[str]] = {}
    judge_scope: Literal["every_call", "triggered_or_sampled"] = "triggered_or_sampled"
    requires: list[str] = []  # dotted CallRecord fields that must all be present, else N/A
    requires_any: list[str] = []  # at least one of these fields must be present, else N/A
    checks: list[CheckSpec]


class LenderConfig(_OutModel):
    """Lender-specific configuration."""

    name_aliases: list[str] = []
    payment_channels_allowlist: dict[str, list[str]] = {}
    contact_allowlist: dict[str, list[str]] = {}


class PolicyPack(_OutModel):
    """A versioned policy pack."""

    pack: str
    version: str
    timezone_default: str = "Asia/Kolkata"
    severity_weights: dict[Severity, float]
    lender: LenderConfig = LenderConfig()
    policies: list[PolicySpec]


class DeadLetter(_OutModel):
    """A record that could not be read."""

    call_id: str | None
    source_file: str
    line_no: int
    errors: list[str]


class EvidenceRef(_OutModel):
    """Evidence reference as returned by the judge."""

    turn_idx: int
    quote: str


class RunSummary(_OutModel):
    """Counters for one pipeline run."""

    input_records: int = 0
    valid: int = 0
    dead_lettered: int = 0
    verdicts_written: int = 0
    skipped_duplicates: int = 0
    retried: int = 0
    late_reruns: int = 0
    judge_requests: int = 0
    judge_errors: int = 0
    layer_latency_ms: dict[str, float] = {}


class Sampler(Protocol):
    """Selects calls for the judge and for human QA."""

    def select_for_judge(self, call: CallRecord) -> bool:
        """Return True if an untriggered call should go to Layer 3."""
        ...

    def select_for_qa(self, call: CallRecord) -> bool:
        """Return True if the call joins the human QA sample."""
        ...


class VerdictSink(Protocol):
    """Where verdicts are written."""

    def has_final(self, idempotency_key: str) -> bool:
        """True if a final (non-retryable) verdict exists for the key."""
        ...

    def write(self, verdict: CallVerdict) -> bool:
        """Insert, or replace a retryable verdict; False if a final one exists."""
        ...
