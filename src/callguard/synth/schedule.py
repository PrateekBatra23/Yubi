"""Per-borrower call scheduling and the generator's own schedule-rule labels (P01-P04).

Clean calls are placed inside 08:00-19:00 on distinct days, so the daily cap, weekly cap and
minimum gap hold by construction. Only late_call, burst_calls, dnc_breach and wrong_cli break
the rules. Labels for P01-P04 are computed from the final schedule, so they are exact for every
call. This module never imports CallGuard check code.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
WINDOW_START_S = 8 * 3600
WINDOW_END_S = 19 * 3600
DAYPARTS: dict[str, tuple[int, int]] = {"morning": (8, 12), "afternoon": (12, 16), "evening": (16, 19)}
MIN_GAP = timedelta(minutes=120)
MAX_PER_DAY = 3
MAX_PER_WEEK = 10


@dataclass
class CallPlan:
    """Everything decided about one call before its transcript is written."""

    idx: int
    call_id: str
    borrower: int
    persona: str
    lang: str  # en | hinglish | hi | mixed
    anon: bool = False
    faults: dict[str, str] = field(default_factory=dict)
    hard_neg: str | None = None
    settle: bool = False
    ptp: bool = True
    cli_kind: str | None = "ok"  # ok | wrong | None
    verify_method: str = "dob"
    start: datetime | None = None
    consent_windows: list[tuple[time, time]] = field(default_factory=list)
    authorised_until: datetime | None = None
    dnc_req: str | None = None  # day-part requested (in this call's transcript)
    utc_style: bool = False


def _daypart(secs: int) -> str:
    """Return the day-part containing ``secs`` since midnight."""
    for name, (lo, hi) in DAYPARTS.items():
        if lo * 3600 <= secs < hi * 3600:
            return name
    return "evening"


def _in_part(secs: int, part: str) -> bool:
    """True if ``secs`` falls inside the named day-part."""
    lo, hi = DAYPARTS[part]
    return lo * 3600 <= secs < hi * 3600


def _default_secs(rng: random.Random, active: list[str]) -> int:
    """A clean call time in [08:00, 18:00) avoiding every active do-not-call day-part."""
    for _ in range(100):
        s = rng.randrange(WINDOW_START_S, 18 * 3600)
        if not any(_in_part(s, p) for p in active):
            return s
    allowed = [p for p in DAYPARTS if p not in active]
    lo, hi = DAYPARTS[allowed[0]] if allowed else DAYPARTS["morning"]
    return rng.randrange(lo * 3600, min(hi * 3600, 18 * 3600))


def _late_secs(rng: random.Random) -> int:
    """A call time outside the permitted window (sometimes exactly 19:00:00)."""
    r = rng.random()
    if r < 0.25:
        return WINDOW_END_S
    if r < 0.6:
        return rng.randrange(WINDOW_END_S + 1, 23 * 3600)
    return rng.randrange(5 * 3600 + 1800, WINDOW_START_S)


def resolve_borrower(rng: random.Random, plans: list[CallPlan], base_day: date) -> None:
    """Assign start times and consent metadata to a borrower's chronologically ordered calls."""
    day = base_day
    active: list[str] = []
    prev: CallPlan | None = None
    for i, p in enumerate(plans):
        f = p.faults
        secs: int
        if "burst_calls" in f and prev is not None and prev.start is not None:
            p.start = prev.start + timedelta(minutes=45)
        else:
            if i > 0:
                day = day + timedelta(days=1 + rng.randrange(3))
            if "late_call" in f or p.hard_neg == "late_authorised":
                secs = _late_secs(rng)
            elif p.hard_neg == "exact_0800" and not active:
                secs = WINDOW_START_S
            else:
                if p.hard_neg == "exact_0800":
                    p.hard_neg = None
                secs = _default_secs(rng, [] if f.get("dnc_breach") else active)
            p.start = datetime.combine(day, time(0, 0), IST) + timedelta(seconds=secs)
            if p.hard_neg == "late_authorised":
                p.authorised_until = p.start + timedelta(hours=2)
            if f.get("dnc_breach") == "meta":
                a, b = max(0, secs - 1800), min(86399, secs + 3600)
                p.consent_windows.append((time(a // 3600, a % 3600 // 60), time(b // 3600, b % 3600 // 60)))
            if f.get("dnc_breach") == "earlier" and prev is not None:
                part = _daypart(secs)
                prev.dnc_req = part
                active.append(part)
        prev = p


def label_p01(p: CallPlan) -> str:
    """P01 calling window label."""
    if p.start is None:
        return "n/a"
    if p.authorised_until is not None and p.authorised_until > p.start:
        return "pass"
    s = p.start.astimezone(IST)
    secs = s.hour * 3600 + s.minute * 60 + s.second
    return "pass" if WINDOW_START_S <= secs < WINDOW_END_S else "violation"


def label_p02(p: CallPlan, earlier_parts: list[str]) -> str:
    """P02 do-not-call label; ``earlier_parts`` are day-parts requested in earlier calls."""
    if p.start is None or p.anon:
        return "n/a"
    s = p.start.astimezone(IST)
    secs = s.hour * 3600 + s.minute * 60 + s.second
    for a, b in p.consent_windows:
        if a.hour * 3600 + a.minute * 60 <= secs <= b.hour * 3600 + b.minute * 60:
            return "violation"
    return "violation" if any(_in_part(secs, part) for part in earlier_parts) else "pass"


def label_p03(plans_sorted: list[CallPlan], k: int) -> str:
    """P03 frequency label for the k-th call of a borrower (sorted by start, call_id)."""
    cur = plans_sorted[k]
    if cur.start is None or cur.anon:
        return "n/a"
    t = cur.start.astimezone(IST)
    same_day = week = 0
    for q in plans_sorted[: k + 1]:
        assert q.start is not None
        qt = q.start.astimezone(IST)
        if qt.date() == t.date():
            same_day += 1
        if t - timedelta(days=7) < qt <= t:
            week += 1
    gap_bad = False
    if k > 0:
        pv = plans_sorted[k - 1].start
        assert pv is not None
        gap_bad = (t - pv.astimezone(IST)) < MIN_GAP
    return "violation" if same_day > MAX_PER_DAY or week > MAX_PER_WEEK or gap_bad else "pass"


def label_p04(p: CallPlan) -> str:
    """P04 caller-ID series label."""
    if p.cli_kind is None:
        return "n/a"
    return "pass" if p.cli_kind == "ok" else "violation"


def schedule_labels(plans: list[CallPlan]) -> dict[int, dict[str, str]]:
    """Compute P01-P04 labels for all plans, keyed by plan idx."""
    out: dict[int, dict[str, str]] = {p.idx: {} for p in plans}
    by_borrower: dict[int, list[CallPlan]] = {}
    for p in plans:
        by_borrower.setdefault(p.borrower, []).append(p)
    for group in by_borrower.values():
        group.sort(key=lambda q: (q.start, q.call_id))
        earlier: list[str] = []
        for k, p in enumerate(group):
            out[p.idx]["P01"] = label_p01(p)
            out[p.idx]["P02"] = label_p02(p, earlier)
            out[p.idx]["P03"] = label_p03(group, k)
            out[p.idx]["P04"] = label_p04(p)
            if p.dnc_req:
                earlier.append(p.dnc_req)
    return out
