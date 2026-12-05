"""deterministic.handover (P13): transfer to a human when the customer asks."""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.deterministic.common import agent_turns, tool_calls_named, turn_quote
from callguard.models import CheckResult, Evidence, Layer, Outcome, Speaker, Trigger

CLEAR_REQUEST_WEIGHT = 0.9


@register("deterministic.handover")
class HandoverCheck:
    """After a customer asks for a human, require a ``transfer_to_human`` call or an agent offer
    of a callback within the next ``window_agent_turns`` agent turns. A clear request (weight
    >= 0.9) without either is a violation; an ambiguous one is left to Layer 3.
    """

    name: ClassVar[str] = "deterministic.handover"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("window_agent_turns",)

    def run(self, ctx: CheckContext) -> CheckResult:
        """Find unhandled human requests."""
        lex = load_lexicon("human_request")
        n = int(ctx.params["window_agent_turns"])
        reqs = []
        for t in ctx.call.turns:
            if t.speaker != Speaker.CUSTOMER:
                continue
            hits = [m for m in lex.scan(ctx.redacted_turns[t.idx])
                    if m.entry.kind == "" and m.entry.speaker in ("customer", "any")]
            if hits:
                reqs.append((t.idx, max(hits, key=lambda m: m.entry.weight)))
        if not reqs:
            return CheckResult(findings=[not_applicable(ctx, self.name, self.layer, "no request for a human")])
        agents = agent_turns(ctx)
        transfers = tool_calls_named(ctx, "transfer_to_human")
        clear: list[Evidence] = []
        vague: list[int] = []
        for idx, m in reqs:
            nxt = [t for t in agents if t.idx > idx][:n]
            end = nxt[-1].idx if nxt else idx
            handled = any(idx <= tc.turn_idx <= end for tc in transfers) or any(
                lex.scan(ctx.redacted_turns[t.idx], {"callback"}) for t in nxt)
            if handled:
                continue
            if m.entry.weight >= CLEAR_REQUEST_WEIGHT:
                clear.append(turn_quote(ctx, idx, m.start, m.end))
                if nxt:
                    clear.append(turn_quote(ctx, nxt[0].idx))
            else:
                vague.append(idx)
        if clear:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                f"customer asked for a human; no transfer or callback offer within {n} agent turns", clear[:3])])
        if vague:
            f = make_finding(ctx, self.name, self.layer, Outcome.UNVERIFIED, 0.7,
                             "ambiguous request for a human: left to layer 3", [turn_quote(ctx, vague[0])])
            return CheckResult(findings=[f], triggers=[Trigger(
                policy_id=ctx.policy.id, reason="handover:ambiguous", turn_idxs=vague)])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "human request was handed over or a callback offered")])
