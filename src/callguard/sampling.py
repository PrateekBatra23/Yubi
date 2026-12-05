"""Stratified, order-independent sampling and Wilson intervals."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Iterable

from callguard.models import CallRecord

Z = 1.96
DPD_BUCKETS = ((30, "0-30"), (60, "31-60"), (90, "61-90"))
Stratum = tuple[str, str, str, str, str]


def dpd_bucket(dpd: int | None) -> str:
    """Days-past-due bucket: 0-30, 31-60, 61-90, over 90, or unknown."""
    if dpd is None:
        return "unknown"
    for top, name in DPD_BUCKETS:
        if dpd <= top:
            return name
    return "over-90"


def stratum_of(call: CallRecord) -> Stratum:
    """(agent_id, agent_version, language, purpose, dpd bucket)."""
    return (call.agent_id, call.agent_version, call.language, call.purpose, dpd_bucket(call.loan.dpd))


def hash_fraction(salt: str, call_id: str) -> float:
    """h = int(sha256(salt + call_id)[:8], 16) / 2**32 in [0, 1)."""
    return int(hashlib.sha256((salt + call_id).encode()).hexdigest()[:8], 16) / 2**32


def select_calls(calls: Iterable[CallRecord], salt: str, rate: float, min_per_stratum: int) -> set[str]:
    """Pick call IDs per stratum: ``h < rate``, topped up with the smallest ``h`` to ``min_per_stratum``
    when the stratum has more eligible calls. Depends only on the set of calls, never on their order.
    """
    strata: dict[Stratum, list[tuple[float, str]]] = defaultdict(list)
    for c in calls:
        strata[stratum_of(c)].append((hash_fraction(salt, c.call_id), c.call_id))
    chosen: set[str] = set()
    for members in strata.values():
        members.sort()
        picked = [cid for h, cid in members if h < rate]
        if len(picked) < min_per_stratum and len(members) > len(picked):
            picked = [cid for _, cid in members[: min(min_per_stratum, len(members))]]
        chosen.update(picked)
    return chosen


class StratifiedSampler:
    """Two independent selections (salts "judge" and "qa") over calls with no violation and no trigger.

    Call :meth:`prepare` with the eligible calls of a batch; in streaming mode (no batch) pass
    ``streaming=True`` and each call is decided by ``h < rate`` alone.
    """

    def __init__(self, rate: float = 0.05, min_per_stratum: int = 3, streaming: bool = False) -> None:
        self.rate, self.min_per_stratum, self.streaming = rate, min_per_stratum, streaming
        self._judge: set[str] = set()
        self._qa: set[str] = set()

    def prepare(self, eligible: Iterable[CallRecord]) -> None:
        """Compute both selections for a batch of eligible calls."""
        calls = list(eligible)
        self._judge = select_calls(calls, "judge", self.rate, self.min_per_stratum)
        self._qa = select_calls(calls, "qa", self.rate, self.min_per_stratum)

    def select_for_judge(self, call: CallRecord) -> bool:
        """True if an untriggered, violation-free call should go to Layer 3."""
        return hash_fraction("judge", call.call_id) < self.rate if self.streaming else call.call_id in self._judge

    def select_for_qa(self, call: CallRecord) -> bool:
        """True if the call joins the human QA sample."""
        return hash_fraction("qa", call.call_id) < self.rate if self.streaming else call.call_id in self._qa


def estimate_violation_rate(violations: int, n: int) -> tuple[float, float, float]:
    """Point estimate and the 95% Wilson interval for ``violations`` out of ``n`` calls."""
    if n <= 0:
        return (0.0, 0.0, 1.0)
    p = violations / n
    denom = 1 + Z * Z / n
    centre = p + Z * Z / (2 * n)
    spread = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n))
    return (p, max(0.0, (centre - spread) / denom), min(1.0, (centre + spread) / denom))


def required_sample_size(margin: float, p: float = 0.5) -> int:
    """n = z^2 p (1 - p) / margin^2, rounded up (about 385 calls for a +/-5% margin)."""
    return math.ceil(Z * Z * p * (1 - p) / (margin * margin))
