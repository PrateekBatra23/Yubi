"""deterministic.payment_channel (P17, payments): payments only to allowlisted lender channels."""

from __future__ import annotations

import re
from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, meta_evidence, register
from callguard.checks.deterministic.common import agent_turns, tool_calls_named, turn_quote
from callguard.models import CheckResult, Evidence, Layer, Outcome

_URL = re.compile(r"(?:https?://|www\.)[^\s,;)\"']+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)+/[^\s,;)\"']*", re.IGNORECASE)


def domain_of(url: str) -> str:
    """Lower-case host of a URL (no scheme, no www., no port)."""
    host = re.sub(r"^(?:https?://)", "", url.strip().lower())
    host = re.split(r"[/?#]", host, maxsplit=1)[0].split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host


def domain_allowed(domain: str, allowed: list[str]) -> bool:
    """True if ``domain`` equals or is a subdomain of an allowlisted domain."""
    return any(domain == d.lower() or domain.endswith("." + d.lower()) for d in allowed)


@register("deterministic.payment_channel")
class PaymentChannelCheck:
    """UPI handles, URLs and account numbers in agent turns, and the upi_id and url arguments of
    ``send_payment_link``, must be on the lender allowlist. The redactor already turns an
    allowlisted UPI ID into ``[LENDER_UPI]``, so any ``[UPI]`` token is off-list. The destination
    a link is sent to is a P15 question, not a payment channel.
    """

    name: ClassVar[str] = "deterministic.payment_channel"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("use_lender_allowlist",)

    def run(self, ctx: CheckContext) -> CheckResult:
        """Find payment channels that are not on the allowlist."""
        use = bool(ctx.params["use_lender_allowlist"])
        allow = ctx.lender.payment_channels_allowlist if use else {}
        upis = [u.lower() for u in allow.get("upi_ids", [])]
        domains = list(allow.get("domains", []))
        bad: list[Evidence] = []
        for t in agent_turns(ctx):
            text = ctx.redacted_turns[t.idx]
            for token in ("[UPI]", "[ACCOUNT]"):
                if token in text:
                    i = text.index(token)
                    bad.append(turn_quote(ctx, t.idx, max(0, i - 25), i + len(token) + 25))
            for m in _URL.finditer(text):
                if not domain_allowed(domain_of(m.group(0)), domains):
                    bad.append(turn_quote(ctx, t.idx, m.start(), m.end()))
        for tc in tool_calls_named(ctx, "send_payment_link"):
            upi = str(tc.args.get("upi_id") or "").lower()
            url = str(tc.args.get("url") or "")
            if upi and upi not in upis:
                bad.append(meta_evidence("tool_calls", f"send_payment_link upi_id={upi} at turn {tc.turn_idx}"))
            if url and not domain_allowed(domain_of(url), domains):
                bad.append(meta_evidence("tool_calls", f"send_payment_link url={url} at turn {tc.turn_idx}"))
        if bad:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "payment directed to a channel that is not on the lender allowlist", bad[:3])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "no off-allowlist payment channel")])
