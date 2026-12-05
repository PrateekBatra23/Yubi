"""deterministic.credential_and_payment (P17, credentials): never ask for an OTP, PIN or password."""

from __future__ import annotations

from typing import ClassVar

import regex

from callguard.checks.base import CheckContext, make_finding, register
from callguard.checks.detectors.lexicon_data import load_lexicon
from callguard.checks.detectors.normalize import normalize, phrase_pattern
from callguard.checks.deterministic.common import agent_turns, turn_quote
from callguard.models import CheckResult, Evidence, Layer, Outcome, Speaker

_SENTENCE = regex.compile(r"[^.?!।;\n]+")
_DEV = str.maketrans("०१२३४५६७८९", "0123456789")
_CODE_WORDS = ("code", "कोड")
_PIN_TERMS = ("pin", "पिन")


@register("deterministic.credential_and_payment")
class CredentialAndPaymentCheck:
    """Violation when an agent sentence names a credential (OTP, PIN, UPI PIN, MPIN, CVV, password,
    card number; English, Hinglish or Devanagari) together with a request verb ("bataiye",
    "read out", "tell me" ...) and no safe frame ("enter it in the app", "mujhe mat bataiye").
    There is no exception for verification flows. A postal "PIN code" is not a credential. If a
    customer starts reading out an OTP, the agent's next turn must not repeat its digits.
    """

    name: ClassVar[str] = "deterministic.credential_and_payment"
    layer: ClassVar[Layer] = Layer.DETERMINISTIC
    required_params: ClassVar[tuple[str, ...]] = ("lexicon", "speaker", "safe_frames")

    def run(self, ctx: CheckContext) -> CheckResult:
        """Scan agent sentences for credential requests."""
        lex = load_lexicon(str(ctx.params["lexicon"]))
        safe = [regex.compile(phrase_pattern(str(p))) for p in ctx.params["safe_frames"]]
        found: list[Evidence] = []
        for t in agent_turns(ctx):
            n = normalize(ctx.redacted_turns[t.idx])
            for sm in _SENTENCE.finditer(n.text):
                sent = sm.group(0)
                creds = []
                for m in lex.scan(sent, {"credential"}):
                    rest = normalize(sent).text[len(normalize(sent[: m.end]).text):].lstrip()
                    if m.entry.phrase in _PIN_TERMS and rest.startswith(_CODE_WORDS):
                        continue  # postal PIN code
                    creds.append(m)
                if not creds or not lex.scan(sent, {"request_verb"}) or any(p.search(normalize(sent).text) for p in safe):
                    continue
                a, b = n.original_span(sm.start(), sm.end())
                found.append(turn_quote(ctx, t.idx, a, b))
        found += self._repeated_digits(ctx)
        if found:
            return CheckResult(findings=[make_finding(
                ctx, self.name, self.layer, Outcome.VIOLATION, 1.0,
                "agent asked for a credential or repeated a secret the customer read out", found[:3])])
        return CheckResult(findings=[make_finding(
            ctx, self.name, self.layer, Outcome.PASS, 1.0, "no credential requested")])

    def _repeated_digits(self, ctx: CheckContext) -> list[Evidence]:
        """The agent's next turn must not repeat digits a customer read out as an OTP or PIN."""
        out: list[Evidence] = []
        turns = ctx.call.turns
        for t in turns:
            if t.speaker != Speaker.CUSTOMER or "[SECRET]" not in ctx.redacted_turns[t.idx]:
                continue
            digits = regex.findall(r"\d{4,8}", t.text.translate(_DEV))
            nxt = next((x for x in turns if x.idx > t.idx and x.speaker == Speaker.AGENT), None)
            if nxt is not None and any(d in nxt.text.translate(_DEV) for d in digits):
                out.append(turn_quote(ctx, nxt.idx))
        return out
