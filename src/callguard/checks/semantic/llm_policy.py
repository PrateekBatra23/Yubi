"""semantic.llm_policy: mark a policy for Layer 3 review. The LLM call itself happens in the
pipeline (M7), which collects this check's Trigger, asks the configured JudgeBackend, and
overrides the outcome per the aggregation rules in ``callguard.aggregate`` -- a Layer 1/2
VIOLATION is never overruled, and any judge failure is UNVERIFIED, never PASS (invariant I2).
"""

from __future__ import annotations

from typing import ClassVar

from callguard.checks.base import CheckContext, make_finding, not_applicable, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.models import CheckResult, Layer, Outcome, Trigger


@register("semantic.llm_policy")
class LlmPolicyCheck:
    """If ``trigger_lexicons`` is set, the policy applies only when one of those lexicons matched
    somewhere in the call (mirroring ``detector.lexicon``'s ``applies_on_hit``); otherwise it is
    judged on every call (``judge_scope: every_call``).
    """

    name: ClassVar[str] = "semantic.llm_policy"
    layer: ClassVar[Layer] = Layer.JUDGE
    required_params: ClassVar[tuple[str, ...]] = ("rubric",)

    def run(self, ctx: CheckContext) -> CheckResult:
        """Return N/A if gated on a trigger lexicon that did not fire, else a pending Layer 3 trigger."""
        trigger_lexicons: list[str] = list(ctx.params.get("trigger_lexicons", []))
        turn_idxs: list[int] = []
        if trigger_lexicons:
            for lex_name in trigger_lexicons:
                lex = load_lexicon(lex_name)
                turn_idxs += [t.idx for t in ctx.call.turns if lex.scan(ctx.redacted_turns[t.idx])]
            if not turn_idxs:
                return CheckResult(findings=[not_applicable(
                    ctx, self.name, self.layer, f"no {'/'.join(trigger_lexicons)} trigger in this call")])
        finding = make_finding(ctx, self.name, self.layer, Outcome.UNVERIFIED, 0.0, "awaiting layer 3 judgement")
        return CheckResult(findings=[finding], triggers=[Trigger(
            policy_id=ctx.policy.id, reason="semantic.llm_policy", turn_idxs=sorted(set(turn_idxs)))])
