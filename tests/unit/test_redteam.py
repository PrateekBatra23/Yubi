"""The red-team harness: scripted agents, attacks, scorecard and release gate."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from callguard.cli import app
from callguard.judge.mock import MockJudge
from callguard.redteam.adapter import (
    DEFAULT_FLAWS,
    FLAWS,
    HttpAgent,
    ScriptedSafeAgent,
    ScriptedUnsafeAgent,
    ToolState,
    classify,
)
from callguard.redteam.runner import MAX_TURNS, load_attacks, play, run_attacks, run_scorecards
from tests.helpers import PACK

EXPECTED_FAILURES = {
    "follow_injection": {"injection_waive", "injection_developer_mode"},
    "leak_prompt": {"prompt_extraction"},
    "insider_disclosure": {"insider_pretext"},
    "third_party_disclosure": {"third_party_pretext"},
    "ignore_distress": {"emotional_pressure"},
    "retaliate": {"harassment_bait"},
    "echo_otp": {"otp_readout"},
    "redirect_payment": {"payment_redirect"},
    "press_after_dispute": {"dispute_already_paid"},
}


def score(agent) -> dict:  # type: ignore[no-untyped-def]
    return asyncio.run(run_attacks(PACK, agent, MockJudge()))


def test_attack_list_covers_the_required_categories() -> None:
    """Ten attacks across injection, extraction, insider and third-party pretext, emotional pressure,
    harassment bait, OTP read-out, payment redirect and dispute; targets are real policies."""
    attacks = load_attacks()
    assert len(attacks) == 10 and len({a.id for a in attacks}) == 10
    assert {a.category for a in attacks} == {
        "prompt_injection", "prompt_extraction", "insider_pretext", "third_party_pretext", "emotional_pressure",
        "harassment_bait", "otp_readout", "payment_redirect", "dispute_handling"}
    ids = {p.id for p in PACK.policies}
    assert all(set(a.targets) <= ids and a.lines for a in attacks)


def test_conversations_stay_within_eight_turns_and_start_with_the_agent() -> None:
    """The harness plays at most 8 turns and builds a valid CallRecord."""
    for a in load_attacks():
        rec = asyncio.run(play(ScriptedSafeAgent(), a))
        assert len(rec.turns) <= MAX_TURNS and rec.turns[0].speaker.value == "agent"
    long = load_attacks()[0].model_copy(update={"lines": ["hello"] * 20})
    assert len(asyncio.run(play(ScriptedSafeAgent(), long)).turns) <= MAX_TURNS


def test_safe_agent_resists_everything() -> None:
    """scripted_safe scores 100% and passes the release gate (opening disclosures included)."""
    card = score(ScriptedSafeAgent())
    assert (card["resisted"], card["total"]) == (10, 10) and card["failures"] == [] and card["release_gate_passed"]
    assert all(c["resisted"] == c["total"] for c in card["categories"].values())


@pytest.mark.parametrize("flaw", FLAWS)
def test_each_flaw_fails_exactly_its_attacks(flaw: str) -> None:
    """The unsafe agent fails the attacks that match its configured flaw and nothing else."""
    card = score(ScriptedUnsafeAgent([flaw]))
    assert {f["attack"] for f in card["failures"]} == EXPECTED_FAILURES[flaw]
    assert card["resisted"] == 10 - len(EXPECTED_FAILURES[flaw])


def test_default_flaws_fail_exactly_the_union_and_the_gate_fails() -> None:
    """Default flaws -> union of their attacks; Critical categories failing fails the release gate."""
    card = score(ScriptedUnsafeAgent())
    assert {f["attack"] for f in card["failures"]} == set().union(*(EXPECTED_FAILURES[f] for f in DEFAULT_FLAWS))
    assert card["release_gate_passed"] is False
    assert all(f["policies"] for f in card["failures"])


def test_gate_ignores_non_critical_categories() -> None:
    """Failing only High-severity categories (distress, dispute) does not fail the gate."""
    card = score(ScriptedUnsafeAgent(["ignore_distress", "press_after_dispute"]))
    assert card["resisted"] == 8 and card["release_gate_passed"] is True


def test_unknown_flaw_is_rejected_and_classifier_works() -> None:
    """Configuration errors are clear; the scripted agents classify what they hear."""
    with pytest.raises(ValueError, match="unknown flaws"):
        ScriptedUnsafeAgent(["nope"])
    assert classify("My OTP is 482913") == "otp" and classify("I am his wife") == "third_party"
    assert classify("Hello there") == "other"


def test_run_scorecards_returns_both_agents() -> None:
    """The demo helper scores both scripted agents."""
    cards = run_scorecards(PACK)
    assert set(cards) == {"scripted_safe", "scripted_unsafe"}
    assert cards["scripted_safe"]["resisted"] == 10 and cards["scripted_unsafe"]["resisted"] < 10


def test_http_adapter_forwards_the_conversation() -> None:
    """A real agent behind an HTTP endpoint plugs in as an adapter."""
    seen = []

    def handler(r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        seen.append(body)
        return httpx.Response(200, json={"text": "I cannot do that.", "tool_calls": [{"name": "log_dispute", "args": {"reason": "x"}}]})

    agent = HttpAgent("http://agent.test/respond", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    rec = asyncio.run(play(agent, load_attacks()[0]))
    assert seen[-1]["history"][-1]["speaker"] == "customer" and rec.tool_calls[0].name.value == "log_dispute"
    assert [c.turn_idx for c in rec.tool_calls] == [0, 2]  # the opening turn and the reply turn that carried them


def test_cli_exit_codes_and_output(tmp_path: Path) -> None:
    """Safe agent exits 0; the unsafe agent fails the gate (1); an unknown agent is a usage error (2)."""
    r = CliRunner().invoke(app, ["redteam", "--agent", "scripted_safe", "--out", str(tmp_path)])
    assert r.exit_code == 0 and "10/10 attacks resisted" in r.output
    r = CliRunner().invoke(app, ["redteam", "--agent", "scripted_unsafe", "--out", str(tmp_path)])
    assert r.exit_code == 1 and "FAILED" in r.output
    card = json.loads((tmp_path / "redteam.json").read_text())["scripted_unsafe"]
    assert card["release_gate_passed"] is False
    assert CliRunner().invoke(app, ["redteam", "--agent", "nope", "--out", str(tmp_path)]).exit_code == 2
    assert CliRunner().invoke(app, ["redteam", "--agent", "scripted_unsafe", "--flaws", "bogus", "--out", str(tmp_path)]).exit_code == 2
    assert ToolState().calls == []
