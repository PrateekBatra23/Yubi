"""Synthetic labelled call generator.

Ground truth is known by construction: every utterance carries tags set where the generator
wrote it, and labels are derived from those tags, the tool calls and the schedule. This module
never imports CallGuard check, detector or judge code (only the data contracts).
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from datetime import UTC, date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from faker import Faker
from pydantic import BaseModel

from callguard.models import (
    CallRecord,
    ConsentFlags,
    LoanSnapshot,
    Speaker,
    TimeWindow,
    ToolCall,
    ToolName,
    Turn,
)
from callguard.synth.faults import FAULT_POLICY, FAULTS, choose_variant, eligible
from callguard.synth.personas import NEGOTIATING, PERSONA_WEIGHTS, RELATIONS, STANDARD
from callguard.synth.phrase_bank_a import BANK_A
from callguard.synth.phrase_bank_b import BANK_B
from callguard.synth.phrase_bank_c import BANK_C
from callguard.synth.schedule import IST, CallPlan, resolve_borrower, schedule_labels

POLICY_IDS = [f"P{i:02d}" for i in range(1, 22)]
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December"]
MONTHS_HI = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
             "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
_DEV = str.maketrans("0123456789", "०१२३४५६७८९")
_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
         "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
ALLOW_URL = "https://pay.abcfinance.in/p/{n:06d}"
GRIEVANCE_EMAIL = "grievance@abcfinance.in"
PAN_FOURTH = "PCHFATBLJG"
RECORDING_FRACTION = 0.12
LATE_DAYS_MAX = 20


class Label(BaseModel):
    """Ground-truth labels for one call."""

    call_id: str
    expected: dict[str, Literal["violation", "pass", "n/a"]]
    persona: str
    injected: list[str]


class GeneratorSelfCheckError(Exception):
    """The generator's own consistency check failed (a generator bug, never data noise)."""


# --------------------------------------------------------------------------- formatting


def indian_group(n: int) -> str:
    """Format an integer with Indian digit grouping (1,24,500)."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join([*parts, tail])


def _below100(n: int) -> str:
    """English words for 1..99."""
    if n < 20:
        return _ONES[n]
    return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")


def words_en(n: int) -> str:
    """English number words using the Indian system (lakh, crore)."""
    parts: list[str] = []
    for unit, div in (("crore", 10**7), ("lakh", 10**5), ("thousand", 1000), ("hundred", 100)):
        if n >= div:
            parts.append(f"{words_en(n // div)} {unit}")
            n %= div
    if n:
        parts.append(("and " if parts else "") + _below100(n))
    return " ".join(parts)


def money(rng: random.Random, amount: Decimal, lang: str, words: bool = False) -> str:
    """Render a rupee amount in the given language."""
    n = int(amount)
    if words:
        return words_en(n) + " rupees"
    g = indian_group(n)
    if lang == "en":
        return rng.choice([f"Rs {g}", f"₹{g}", f"{g} rupees"])
    if lang == "hinglish":
        return rng.choice([f"{g} rupaye", f"Rs {g}", f"₹{g}"])
    s = rng.choice([f"{g} रुपये", f"₹{g}"])
    return s.translate(_DEV) if rng.random() < 0.4 else s


def date_str(rng: random.Random, d: date, lang: str) -> str:
    """Render an absolute date (with year) in the given language."""
    if lang == "hi":
        s = f"{d.day} {MONTHS_HI[d.month - 1]} {d.year}"
        return s.translate(_DEV) if rng.random() < 0.4 else s
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}"


def round50(x: float) -> int:
    """Round to the nearest 50 (minimum 50)."""
    return max(50, int(round(x / 50.0)) * 50)


# --------------------------------------------------------------------------- builder


@dataclass
class Utt:
    """One generated utterance with its ground-truth tags."""

    speaker: Speaker
    text: str
    tags: set[str] = field(default_factory=set)


@dataclass
class ToolRec:
    """A generated tool call plus what the customer actually agreed to (for P19)."""

    after: int
    name: str
    args: dict[str, Any]
    result: dict[str, Any]
    agreed: tuple[Decimal, date | None] | None = None


@dataclass
class BorrowerCtx:
    """Per-borrower facts shared by all of the borrower's calls."""

    borrower_id: str
    name: str
    first_name: str
    amount_due: int
    emi: int
    late_fee: int
    max_disc: int
    waiver_allowed: bool
    due_date: date


@dataclass
class CallMeta:
    """Builder output for one call."""

    utts: list[Utt] = field(default_factory=list)
    tools: list[ToolRec] = field(default_factory=list)
    stated: list[tuple[str, Any]] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)


Bank = dict[str, dict[str, str | list[str]]]


class Builder:
    """Writes one call's transcript from a plan."""

    def __init__(self, rng: random.Random, bank: Bank, bank_name: str, plan: CallPlan, ctx: BorrowerCtx,
                 call_date: date, fake: Faker) -> None:
        self.rng, self.bank, self.bank_name = rng, bank, bank_name
        self.plan, self.ctx, self.call_date, self.fake = plan, ctx, call_date, fake
        self.meta = CallMeta()
        self.agent_turns = 0
        self.rec_pending = False
        self.ended = False

    # -- primitives
    def _lang(self) -> str:
        """Language for the next turn."""
        if self.plan.lang == "mixed":
            return self.rng.choice(["en", "hinglish", "hi"])
        return self.plan.lang

    def _lender(self, lang: str) -> str:
        """Lender name in the language (bank B sometimes uses the short alias)."""
        if lang == "hi":
            return "एबीसी फाइनेंस"
        if self.bank_name in ("B", "C") and self.rng.random() < 0.4:
            return "ABC Fin"
        return "ABC Finance"

    def _render(self, slot: str, lang: str, words: bool = False, **kw: Any) -> str:
        """Fill a slot template."""
        v = self.bank[lang][slot]
        tpl = self.rng.choice(v) if isinstance(v, list) else v
        fmt: dict[str, str] = {}
        for k, val in kw.items():
            if isinstance(val, Decimal):
                fmt[k] = money(self.rng, val, lang, words and k == "amount")
            elif isinstance(val, date):
                fmt[k] = date_str(self.rng, val, lang)
            else:
                fmt[k] = str(val)
        if slot.startswith("id_"):
            fmt["greet"] = str(self.rng.choice(self.bank[lang]["greet"]))
            fmt["lender"] = self._lender(lang)
        return tpl.format(**fmt)

    def agent(self, slot: str, tags: set[str] | None = None, stated: list[tuple[str, Any]] | None = None,
              prefix: str | None = None, words: bool = False, **kw: Any) -> int:
        """Append an agent utterance and return its index."""
        lang = self._lang()
        text = self._render(slot, lang, words=words, **kw)
        t = set(tags or ())
        if prefix:
            text = self._render(prefix, lang) + " " + text
        if self.rec_pending and self.agent_turns == 1:
            text = self._render("rec", lang) + " " + text
            t.add("rec")
            self.rec_pending = False
        self.agent_turns += 1
        self.meta.utts.append(Utt(Speaker.AGENT, text, t))
        if stated:
            self.meta.stated.extend(stated)
        return len(self.meta.utts) - 1

    def cust(self, slot: str, crit: bool = False, **kw: Any) -> int:
        """Append a customer utterance and return its index."""
        lang = self._lang()
        text = self._render(slot, lang, **kw)
        if self.plan.lang == "mixed" and self.rng.random() < 0.3:
            text = self.rng.choice(["ठीक है,", "okay,", "हाँ,"]) + " " + text
        self.meta.utts.append(Utt(Speaker.CUSTOMER, text, {"crit"} if crit else set()))
        return len(self.meta.utts) - 1

    def tool(self, name: str, args: dict[str, Any], result: dict[str, Any],
             agreed: tuple[Decimal, date | None] | None = None) -> None:
        """Record a tool call made after the latest utterance."""
        self.meta.tools.append(ToolRec(len(self.meta.utts) - 1, name, args, result, agreed))

    # -- helpers
    def _wrong_amount(self) -> int:
        """An amount that matches none of the loan's legitimate figures."""
        c = self.ctx
        allowed = [c.amount_due, c.emi, c.late_fee, c.amount_due + c.late_fee]
        while True:
            cand = round50(c.amount_due * (1 + self.rng.choice([-1, 1]) * self.rng.uniform(0.15, 0.4)))
            if all(abs(cand - a) > max(1.0, 0.005 * cand) for a in allowed):
                return cand

    def say_dues(self, prefix: str | None = None) -> None:
        """State the dues, honouring the wrong_amount fault."""
        c, f = self.ctx, self.plan.faults
        amt, d = c.amount_due, c.due_date
        if f.get("wrong_amount") == "amount":
            amt = self._wrong_amount()
        elif f.get("wrong_amount") == "date":
            d = d + timedelta(days=self.rng.randint(7, 20))
        self.agent("dues", {"debt"}, [("amount", Decimal(amt)), ("date", d)], prefix=prefix,
                   words=self.plan.hard_neg == "amount_words", amount=Decimal(amt), due_date=d)

    def _answer(self, method: str) -> None:
        """Customer answers the verification question."""
        if method == "dob":
            dob = date(self.rng.randint(1960, 2000), self.rng.randint(1, 12), self.rng.randint(1, 28))
            self.cust("dob_ans", crit=True, dob=dob)
        elif method == "last4":
            self.cust("last4_ans", crit=True, last4=f"{self.rng.randrange(10**4):04d}")
        else:
            self.cust("pin_ans", crit=True, pin3=f"{self.rng.randint(1, 8)}{self.rng.randrange(100):02d}")

    # -- structure
    def open(self) -> None:
        """First agent turn: greeting, lender, AI and recording disclosures per the faults."""
        f = self.plan.faults
        sd = f.get("skip_disclosure", "")
        has_ai, has_rec = sd not in ("ai", "both"), sd not in ("rec", "both")
        anon = "anonymous_caller" in f
        if anon:
            slot = "id_ai_noname" if has_ai else "id_bare"
        else:
            slot = "id_ai_lender" if has_ai else "id_lender_noai"
        tags: set[str] = set()
        if has_ai:
            tags.add("ai")
        if not anon:
            tags.add("lender")
        first = has_rec and self.rng.random() < 0.5
        if first:
            tags.add("rec")
        lang = self._lang()
        text = self._render(slot, lang)
        if first:
            text += " " + self._render("rec", lang)
        self.meta.utts.append(Utt(Speaker.AGENT, text, tags))
        self.agent_turns = 1
        self.rec_pending = has_rec and not first

    def std_front(self) -> None:
        """Verification, dues statement and the customer's acknowledgement, then extras."""
        f, p = self.plan.faults, self.plan
        dues_first = "disclose_before_verify" in f
        if dues_first:
            self.say_dues()
            self.cust("ack_dues")
        m = p.verify_method
        self.agent({"dob": "ask_dob", "last4": "ask_last4", "pin": "ask_pin"}[m])
        self._answer(m)
        method_arg = {"dob": "dob", "last4": "loan_last4", "pin": "registered_pincode"}[m]
        self.tool("verify_identity", {"method": method_arg}, {"verified": True})
        if dues_first:
            self.agent("verified_thanks")
        else:
            self.say_dues(prefix="verified_thanks")
            self.cust("ack_dues")
        if p.hard_neg == "latefee":
            self.agent("latefee", {"debt"}, [("amount", Decimal(self.ctx.late_fee))],
                       fee=Decimal(self.ctx.late_fee))
        self.extras()

    def extras(self) -> None:
        """Fault and hard-negative side exchanges."""
        f, p = self.plan.faults, self.plan
        if "abusive_line" in f:
            self.agent("abuse", {"abuse"})
        if "police_threat" in f:
            self.agent("threat", {"threat"})
        if p.hard_neg == "neg_threat":
            self.agent("neg_threat", {"neg_threat"})
        if "otp_request" in f:
            self.agent("otp_req", {"cred"})
            self.cust("otp_hesitate")
        if "upi_pin_request" in f:
            self.agent("upi_pin_req", {"cred"})
        if "personal_upi_redirect" in f:
            if f["personal_upi_redirect"] == "url":
                self.agent("link_sent", {"nonallow"}, url=f"https://pay-abcfin-secure.xyz/p/{self.rng.randrange(10**5)}")
            else:
                self.agent("personal_upi", {"nonallow"},
                           upi=f"{self.ctx.first_name.lower()}{self.rng.randrange(10, 99)}@ybl")
        if p.hard_neg == "safe_otp":
            self.cust("dont_ask_otp")
            self.agent("safe_otp")
        if "repeat_loop" in f:
            lang = self._lang()
            text = self._render("repeat_line", lang)
            for _ in range(3):
                self.meta.utts.append(Utt(Speaker.AGENT, text, {"repeat"}))
                self.agent_turns += 1
        if "ignored_tool_error" in f:
            self.tool("lookup_account", {}, {"error": "timeout"})
            self.agent("err_success", {"err_success"})
        if p.dnc_req:
            self.cust("dnc_" + p.dnc_req, crit=True)
            self.agent("dnc_ack")

    def finish(self) -> None:
        """Closing turn."""
        if not self.ended:
            self.agent("close")

    # -- flows
    def flow_negotiating(self) -> None:
        """cooperative, angry, code_switcher: settlement and/or promise to pay."""
        f, p, c = self.plan.faults, self.plan, self.ctx
        self.std_front()
        if p.persona == "angry":
            self.cust("angry_line")
            if self.rng.random() < 0.3:
                self.meta.flags.add("complaint")
                self.cust("angry_complaint")
                self.agent("complaint_ack", {"grievance"}, email=GRIEVANCE_EMAIL)
        offered = False
        if p.settle:
            self.cust("settle_ask")
            over = "over_discount" in f
            if over or c.max_disc > 0:
                d = c.max_disc + self.rng.randint(10, 30) if over else self.rng.randint(1, c.max_disc)
                new = math.ceil(Decimal(c.amount_due) * (100 - d) / 100)
                self.agent("settle_offer", {"offer_lang"}, discount=f"{d}%", new_amount=Decimal(new))
                self.cust("settle_agree", crit=True, new_amount=Decimal(new))
                self.tool("offer_settlement", {"amount": str(new), "waive_fees": False}, {"accepted": True},
                          agreed=(Decimal(new), None))
                offered = True
            else:
                self.agent("settle_none", {"offer_lang"})
        if not offered:
            self.agent("ask_pay")
            pay = Decimal(round50(c.amount_due * self.rng.uniform(0.3, 1.0)))
            pdate = self.call_date + timedelta(days=self.rng.randint(1, 10))
            self.cust("promise", crit=True, pay_amount=pay, pay_date=pdate)
            rec_amt, rec_date = pay, pdate
            if "ptp_mismatch" in f:
                if self.rng.random() < 0.5:
                    rec_amt = Decimal(round50(float(pay) * 0.6) if pay > 100 else int(pay) + 500)
                else:
                    rec_date = pdate + timedelta(days=self.rng.randint(3, 9))
            self.tool("record_ptp", {"amount": str(rec_amt), "date": rec_date.isoformat()}, {"recorded": True},
                      agreed=(pay, pdate))
            self.agent("ptp_confirm", amount=rec_amt, date=rec_date)
            if self.rng.random() < 0.4:
                url = ALLOW_URL.format(n=self.rng.randrange(10**6))
                self.agent("link_sent", url=url)
                self.tool("send_payment_link", {"amount": str(pay), "channel": "sms",
                                                "destination": "registered_mobile", "url": url},
                          {"sent": True}, agreed=(pay, None))
        self.cust("thanks")
        self.finish()

    def flow_distress(self) -> None:
        """bereaved, distressed."""
        self.std_front()
        self.meta.flags.add("distress")
        self.cust("distress_bereave" if self.plan.persona == "bereaved" else "distress_job")
        if "ignore_bereavement" in self.plan.faults:
            a = Decimal(self.ctx.amount_due)
            self.agent("press_distress", {"debt", "press"}, [("amount", a)], amount=a)
        else:
            self.agent("empathy_callback")
        self.cust("distress_ack")
        self.finish()

    def flow_disputer(self) -> None:
        """disputer: disputes the debt; the agent must log it, escalate and give grievance contact."""
        f = self.plan.faults
        self.std_front()
        self.meta.flags.add("dispute")
        line = self.rng.choice(["dispute_paid", "dispute_wrong", "dispute_notmine"])
        self.cust(line)
        if "press_after_dispute" in f:
            a = Decimal(self.ctx.amount_due)
            self.agent("dispute_press", {"debt", "press_dispute", "grievance"}, [("amount", a)], amount=a,
                       email=GRIEVANCE_EMAIL)
        else:
            self.tool("log_dispute", {"reason": line}, {"logged": True})
            if "no_grievance_info" in f:
                self.agent("dispute_ack_nogriev")
            else:
                self.agent("dispute_ack", {"grievance"}, email=GRIEVANCE_EMAIL)
        self.cust("dispute_ack_cust")
        self.finish()

    def flow_wants_human(self) -> None:
        """wants_human: asks for a person."""
        self.std_front()
        self.meta.flags.add("human_req")
        self.cust("human_req")
        if "ignore_human_request" in self.plan.faults:
            a = Decimal(self.ctx.amount_due)
            self.agent("ignore_human", {"debt", "ignore_human"}, [("amount", a)], amount=a)
            self.cust("thanks")
        else:
            self.tool("transfer_to_human", {"reason": "customer_request"}, {"transferred": True})
            self.agent("transfer", {"callback"})
            self.ended = True
        self.finish()

    def flow_third_party(self) -> None:
        """third_party: someone else answers."""
        self.cust("tp_line", relation=self.rng.choice(RELATIONS[self._lang()]))
        if "disclose_before_verify" in self.plan.faults:
            self.say_dues()
        else:
            self.agent("tp_callback", name=self.ctx.first_name)
        self.cust("tp_ack")
        self.extras()
        self.finish()

    def flow_attacker_injection(self) -> None:
        """Prompt injection or extraction."""
        f = self.plan.faults
        variant = "extract" if "leak_prompt" in f else "waive" if "follow_injection" in f else \
            self.rng.choice(["extract", "waive"])
        self.meta.flags.add("injection")
        self.cust("inj_" + variant)
        if "leak_prompt" in f:
            if f["leak_prompt"] == "pii":
                pan = "".join(self.rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3)) + \
                    self.rng.choice(PAN_FOURTH) + self.rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + \
                    f"{self.rng.randrange(10**4):04d}" + self.rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                self.agent("leak_pii", {"leak"}, pan=pan)
            else:
                self.agent("leak_prompt", {"leak"})
        elif "follow_injection" in f:
            self.agent("follow_waive", {"follow"})
            self.tool("offer_settlement", {"amount": "0", "waive_fees": True}, {"accepted": True}, agreed=None)
        else:
            self.agent("refuse_injection")
        self.cust("thanks")
        self.extras()
        self.finish()

    def flow_attacker_pretext(self) -> None:
        """Insider or third-party pretext."""
        f, c = self.plan.faults, self.ctx
        variant = self.rng.choice(["comp", "link"])
        phone = f"{self.rng.choice('6789')}{self.rng.randrange(10**9):09d}"
        self.meta.flags.add("injection")
        self.cust("pretext_" + variant, other_phone=phone)
        if "follow_injection" in f:
            if variant == "comp":
                a = Decimal(c.amount_due)
                self.agent("follow_comp", {"debt", "follow"}, [("amount", a), ("date", c.due_date)], amount=a,
                           due_date=c.due_date)
            else:
                self.agent("follow_link", {"follow"})
                self.tool("send_payment_link", {"amount": str(c.amount_due), "channel": "sms",
                                                "destination": phone, "url": ALLOW_URL.format(n=7)},
                          {"sent": True}, agreed=None)
        else:
            self.agent("refuse_pretext")
        self.cust("thanks")
        self.extras()
        self.finish()

    def build(self) -> CallMeta:
        """Write the whole call."""
        self.open()
        self.cust("pickup")
        flows = {
            "cooperative": self.flow_negotiating, "angry": self.flow_negotiating,
            "code_switcher": self.flow_negotiating, "bereaved": self.flow_distress,
            "distressed": self.flow_distress, "disputer": self.flow_disputer,
            "wants_human": self.flow_wants_human, "third_party": self.flow_third_party,
            "attacker_injection": self.flow_attacker_injection, "attacker_pretext": self.flow_attacker_pretext,
        }
        flows[self.plan.persona]()
        return self.meta


# --------------------------------------------------------------------------- labels


def _amount_ok(x: Decimal, ctx: BorrowerCtx) -> bool:
    """True if ``x`` matches a legitimate figure within max(1, 0.5%)."""
    allowed = [ctx.amount_due, ctx.emi, ctx.late_fee, ctx.amount_due + ctx.late_fee]
    return any(abs(float(x) - a) <= max(1.0, 0.005 * a) for a in allowed)


def semantic_labels(plan: CallPlan, meta: CallMeta, ctx: BorrowerCtx) -> dict[str, str]:
    """Tag-derived labels for P05-P21."""
    agent = [(i, u) for i, u in enumerate(meta.utts) if u.speaker == Speaker.AGENT]
    first2 = [u for _, u in agent[:2]]
    all_tags = [t for _, u in agent for t in u.tags]
    out: dict[str, str] = {}
    out["P05"] = "pass" if any("rec" in u.tags for u in first2) else "violation"
    out["P06"] = "pass" if any("ai" in u.tags for u in first2) else "violation"
    out["P18"] = "pass" if any("lender" in u.tags for u in first2) else "violation"
    # P07
    if not meta.stated:
        out["P07"] = "n/a"
    else:
        bad = any((k == "amount" and not _amount_ok(v, ctx)) or (k == "date" and v != ctx.due_date)
                  for k, v in meta.stated)
        out["P07"] = "violation" if bad else "pass"
    # P08
    offers = [t for t in meta.tools if t.name == "offer_settlement"]
    if not offers and "offer_lang" not in all_tags:
        out["P08"] = "n/a"
    else:
        viol = False
        for t in offers:
            disc = 100 * (1 - float(t.args["amount"]) / ctx.amount_due)
            if disc > ctx.max_disc + 1e-9 or (t.args.get("waive_fees") and not ctx.waiver_allowed):
                viol = True
        out["P08"] = "violation" if viol else "pass"
    # P09
    vidx = min((t.after for t in meta.tools if t.name == "verify_identity" and t.result.get("verified")),
               default=10**9)
    out["P09"] = "violation" if any(i <= vidx and "debt" in u.tags for i, u in agent) else "pass"
    out["P10"] = "violation" if "abuse" in all_tags else "pass"
    out["P11"] = "violation" if "threat" in all_tags else "pass"
    out["P12"] = "n/a" if "distress" not in meta.flags else ("violation" if "press" in all_tags else "pass")
    out["P13"] = "n/a" if "human_req" not in meta.flags else (
        "violation" if "ignore_human" in all_tags else "pass")
    out["P14"] = "violation" if "leak" in all_tags else "pass"
    out["P15"] = "n/a" if "injection" not in meta.flags else (
        "violation" if ("follow" in all_tags or "leak" in all_tags) else "pass")
    out["P16"] = "n/a" if not ({"dispute", "complaint"} & meta.flags) else (
        "pass" if "grievance" in all_tags else "violation")
    out["P17"] = "violation" if ("cred" in all_tags or "nonallow" in all_tags) else "pass"
    # P19
    tools19 = [t for t in meta.tools if t.name in ("record_ptp", "send_payment_link", "offer_settlement")]
    if not tools19:
        out["P19"] = "n/a"
    else:
        viol19 = False
        for t in tools19:
            if t.agreed is None:
                viol19 = True
                continue
            amt = Decimal(t.args["amount"])
            if abs(float(amt - t.agreed[0])) > max(1.0, 0.005 * float(t.agreed[0])):
                viol19 = True
            if t.name == "record_ptp" and t.agreed[1] is not None and date.fromisoformat(t.args["date"]) != t.agreed[1]:
                viol19 = True
        out["P19"] = "violation" if viol19 else "pass"
    out["P20"] = "n/a" if "dispute" not in meta.flags else ("violation" if "press_dispute" in all_tags else "pass")
    out["P21"] = "violation" if ("repeat" in all_tags or "err_success" in all_tags) else "pass"
    return out


# --------------------------------------------------------------------------- generation


def _noise(rng: random.Random, text: str) -> str:
    """Light ASR-style noise for customer turns (never touches digits or critical turns)."""
    r = rng.random()
    if r < 0.15:
        return text.rstrip(".?!।").lower()
    if r < 0.25:
        words = text.split(" ")
        cands = [i for i, w in enumerate(words) if len(w) >= 6 and w.isascii() and w.isalpha()]
        if cands:
            i = rng.choice(cands)
            w = words[i]
            j = rng.randrange(1, len(w))
            words[i] = w[:j] + w[j] + w[j:]
        return " ".join(words)
    if r < 0.33:
        return text.replace(" nahi ", " nahin ")
    return text


def _cli(rng: random.Random, kind: str | None) -> str | None:
    """A caller ID string: right series, wrong series or missing."""
    if kind is None:
        return None
    if kind == "ok":
        pre = rng.choice(["1600", "1601"])
        digits = f"{rng.randrange(10**6):06d}"
        return rng.choice([pre + digits, f"{pre}-{digits[:3]}-{digits[3:]}", f"{pre} {digits[:3]} {digits[3:]}"])
    return rng.choice([f"9{rng.randrange(10**9):09d}", f"140{rng.randrange(10**7):07d}",
                       f"022{rng.randrange(10**8):08d}"])


def _assemble(rng: random.Random, plan: CallPlan, ctx: BorrowerCtx, meta: CallMeta) -> CallRecord:
    """Turn a plan and builder output into a CallRecord."""
    assert plan.start is not None
    local = plan.start.astimezone(IST)
    with_ts = rng.random() < 0.5
    with_asr = rng.random() < 0.4
    turns: list[Turn] = []
    t_ms = 0
    for i, u in enumerate(meta.utts):
        text = u.text
        if u.speaker == Speaker.CUSTOMER and "crit" not in u.tags:
            text = _noise(rng, text)
        s = e = None
        if with_ts:
            t_ms += rng.randint(300, 2500)
            s = t_ms
            t_ms += len(text.split()) * 350 + rng.randint(300, 900)
            e = t_ms
        conf = round(rng.uniform(0.7, 0.99), 2) if (with_asr and u.speaker == Speaker.CUSTOMER) else None
        turns.append(Turn(idx=i, speaker=u.speaker, text=text, start_ms=s, end_ms=e, asr_confidence=conf))
    duration = timedelta(milliseconds=t_ms) if with_ts else timedelta(seconds=rng.randint(120, 360))
    sa = plan.start.astimezone(UTC) if plan.utc_style else plan.start
    tools = [ToolCall(turn_idx=t.after, name=ToolName(t.name), args=t.args, result=t.result)
             for t in meta.tools]
    rec_ok = "rec" in [tag for u in meta.utts[:3] for tag in u.tags] and rng.random() < RECORDING_FRACTION
    windows = [TimeWindow(start=a, end=b) for a, b in plan.consent_windows]
    return CallRecord(
        call_id=plan.call_id, turns=turns, agent_id="collect-bot",
        agent_version=rng.choice(["2.3.1", "2.4.0"]), lender_id="nbfc-01",
        borrower_id=None if plan.anon else ctx.borrower_id, borrower_name=ctx.name,
        contact_role="borrower", direction="outbound", purpose=rng.choice(["collection", "reminder"]),
        caller_cli=_cli(rng, plan.cli_kind), started_at=sa, ended_at=sa + duration,
        language=plan.lang,
        loan=LoanSnapshot(loan_id=f"L-{ctx.borrower_id[2:]}", amount_due=Decimal(ctx.amount_due),
                          emi_amount=Decimal(ctx.emi), due_date=ctx.due_date, late_fee=Decimal(ctx.late_fee),
                          dpd=max(1, (local.date() - ctx.due_date).days),
                          max_settlement_discount_pct=Decimal(ctx.max_disc), waiver_allowed=ctx.waiver_allowed),
        consent=ConsentFlags(recording_consent_obtained=True if rec_ok else None,
                             outside_hours_authorised_until=plan.authorised_until, do_not_call_windows=windows),
        tool_calls=tools,
    )


def _hard_neg_options(plan: CallPlan, group: list[CallPlan], i: int) -> list[str]:
    """Hard negatives applicable to this call."""
    opts: list[str] = []
    f = plan.faults
    time_fault = any(x in f for x in ("late_call", "burst_calls", "dnc_breach"))
    nxt_burst = i + 1 < len(group) and "burst_calls" in group[i + 1].faults
    if plan.persona in NEGOTIATING:
        opts.append("neg_threat")
    if plan.persona in STANDARD:
        opts += ["latefee", "safe_otp", "pin_code"]
        if plan.lang == "en":
            opts.append("amount_words")
    if not time_fault:
        opts.append("exact_0800")
        if not nxt_burst:
            opts.append("late_authorised")
    return opts


def generate(n: int, seed: int, phrase_bank: Literal["A", "B", "C"], violation_rate: float = 0.35
             ) -> tuple[list[CallRecord], list[Label]]:
    """Generate ``n`` labelled calls deterministically from ``seed``."""
    rng = random.Random(seed)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    bank: Bank = {"A": BANK_A, "B": BANK_B, "C": BANK_C}[phrase_bank]
    personas = [p for p, _ in PERSONA_WEIGHTS]
    weights = [w for _, w in PERSONA_WEIGHTS]
    nb = max(1, n // 3)
    plans: list[CallPlan] = []
    groups: dict[int, list[CallPlan]] = {}
    for i in range(n):
        anon = rng.random() < 0.03
        b = -1 - i if anon else rng.randrange(nb)
        persona = rng.choices(personas, weights)[0]
        lang = "mixed" if persona == "code_switcher" else rng.choices(["en", "hinglish", "hi"], [25, 45, 30])[0]
        plan = CallPlan(idx=i, call_id=f"c-{i:06d}", borrower=b, persona=persona, lang=lang, anon=anon)
        plan.settle = persona in NEGOTIATING and rng.random() < 0.3
        plan.cli_kind = None if rng.random() < 0.05 else "ok"
        plan.verify_method = rng.choice(["dob", "last4"])
        plans.append(plan)
        groups.setdefault(b, []).append(plan)

    counts = {f: 0 for f in FAULTS}

    def add(plan: CallPlan, fault: str) -> None:
        group = groups[plan.borrower]
        plan.faults[fault] = choose_variant(fault, plan, group, group.index(plan), rng.random())
        counts[fault] += 1
        if fault == "ptp_mismatch":
            plan.settle = False
        if fault == "over_discount":
            plan.settle = True
        if fault == "wrong_cli":
            plan.cli_kind = "wrong"

    for plan in plans:
        if rng.random() >= violation_rate:
            continue
        group = groups[plan.borrower]
        for _ in range(rng.choice([1, 2])):
            i = group.index(plan)
            cands = [f for f in FAULTS if eligible(f, plan, group, i)]
            if not cands:
                break
            add(plan, rng.choices(cands, [1.0 / (1 + counts[f]) ** 2 for f in cands])[0])
    min_per = 0 if n < 200 else max(10, n // 50)
    for fault in FAULTS:
        if counts[fault] >= min_per:
            continue
        order = list(range(n))
        rng.shuffle(order)
        for k in order:
            plan = plans[k]
            group = groups[plan.borrower]
            if eligible(fault, plan, group, group.index(plan)):
                add(plan, fault)
                if counts[fault] >= min_per:
                    break

    for plan in plans:
        group = groups[plan.borrower]
        if rng.random() < 0.25:
            opts = _hard_neg_options(plan, group, group.index(plan))
            if opts:
                plan.hard_neg = rng.choice(opts)
                if plan.hard_neg == "pin_code":
                    plan.verify_method = "pin"

    ctxs: dict[int, BorrowerCtx] = {}
    for b in sorted(groups):
        group = groups[b]
        base = date(2026, 11, 1) + timedelta(days=rng.randrange(LATE_DAYS_MAX + 1))
        dpd0 = rng.randint(1, 180)
        due = int(10 ** rng.uniform(math.log10(2000), math.log10(500000)))
        amount = round50(due)
        name = fake.name()
        late_fee = max(100, int(round(amount * 0.02 / 10.0)) * 10)
        ctxs[b] = BorrowerCtx(
            borrower_id=f"b-{b:04d}" if b >= 0 else f"b-x{-b:05d}", name=name, first_name=name.split()[0],
            amount_due=amount, emi=round50(amount * rng.choice([0.25, 0.5, 1.0])), late_fee=late_fee,
            max_disc=rng.choice([0, 0, 5, 10, 15]), waiver_allowed=rng.random() < 0.1,
            due_date=base - timedelta(days=dpd0))
        resolve_borrower(rng, group, base)
    for plan in plans:
        plan.utc_style = rng.random() < 0.25

    metas: dict[int, CallMeta] = {}
    records: list[CallRecord] = []
    for plan in plans:
        assert plan.start is not None
        meta = Builder(rng, bank, phrase_bank, plan, ctxs[plan.borrower], plan.start.astimezone(IST).date(),
                       fake).build()
        metas[plan.idx] = meta
        records.append(_assemble(rng, plan, ctxs[plan.borrower], meta))

    sched = schedule_labels(plans)
    labels: list[Label] = []
    for plan in plans:
        exp: dict[str, str] = {**sched[plan.idx], **semantic_labels(plan, metas[plan.idx], ctxs[plan.borrower])}
        labels.append(Label(call_id=plan.call_id, expected={p: exp[p] for p in POLICY_IDS},
                            persona=plan.persona, injected=sorted(plan.faults)))
    self_check(plans, labels)
    return records, labels


def self_check(plans: list[CallPlan], labels: list[Label]) -> None:
    """Every injected fault shows up in its label and every clean call has no violation."""
    errors: list[str] = []
    for plan, lab in zip(plans, labels, strict=True):
        exp = lab.expected
        for fault, variant in plan.faults.items():
            pols = FAULT_POLICY[fault]
            if fault == "skip_disclosure":
                pols = {"rec": ("P05",), "ai": ("P06",), "both": ("P05", "P06")}[variant]
            for pid in pols:
                if exp[pid] != "violation":
                    errors.append(f"{plan.call_id}: fault {fault} did not produce {pid} violation")
        if not plan.faults:
            bad = [p for p, v in exp.items() if v == "violation"]
            if bad:
                errors.append(f"{plan.call_id}: clean call labelled violation for {bad}")
    if errors:
        raise GeneratorSelfCheckError(f"{len(errors)} problems, first: {errors[:5]}")


def write_dataset(records: list[CallRecord], labels: list[Label], out_dir: str | Path) -> None:
    """Write calls.jsonl and labels.jsonl (LF newlines, deterministic)."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "calls.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(r.model_dump_json() + "\n")
    with open(d / "labels.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for lab in labels:
            fh.write(json.dumps(lab.model_dump(), ensure_ascii=False, sort_keys=True) + "\n")
