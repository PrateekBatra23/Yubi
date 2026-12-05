# Progress

| Milestone | Status | Verified by | Commit |
|---|---|---|---|
| 1 Scaffold | done locally (Docker build pending, daemon down) | uv run pytest, ruff, mypy, callguard --help | see git log |
| 2 Contracts first | done | pytest tests/unit, ruff, mypy | see git log |
| 3 Synthetic generator | done | pytest tests/unit, byte-identical regen, every fault >= 10 in 400 | see git log |
| 4 Ingest, redaction, Layer 2 | done | pytest (199 tests incl. I5, I11 stress seeds), ruff, mypy | see git log |
| 5 Layer 1 and state store | done | pytest (incl. I3, I9, I13, I14, example record), ruff, mypy | see git log |
| 6 Judge layer | done | pytest (439 tests incl. I2, I12, judge-injection), ruff, mypy; real-provider audit skipped (no key) | see git log |
| 7 Pipeline, scoring, routing, sampling, sinks | done | pytest (472 tests incl. I1 I4 I6 I7 I8 I9 batch+replay I10), ruff, mypy, bench 245 calls/s | see git log |
| 8 Eval, bench, report | done | pytest, ruff, mypy, `callguard demo` ~40 s offline | see git log |
| 9 Red-team harness | not started | | |
| 10 Docs and freeze | not started | | |

## Last session
- Done and committed: M1-M8 (eval metrics, full benchmark with cost model, HTML report, `callguard demo/eval/report/bench`, replay).
- Open problems: Docker daemon was down (Docker build / `make run` timing unverified); no `make` on this host; real-LLM audit skipped (no key). Only ONE session may edit the repo at a time.
- Next step: M9 red-team harness: `redteam/adapter.py` (AgentAdapter protocol, ScriptedSafeAgent, ScriptedUnsafeAgent with configurable flaws), `attacks.yaml` (10 attacks), `runner.py` (play up to 8 turns, build a CallRecord, run the normal pipeline, scorecard per category, release gate), `run_scorecards(pack, judge_settings)` returning {agent: {resisted,total,categories,failures,release_gate_passed}} (the demo and report already call it), `callguard redteam --agent scripted_safe|scripted_unsafe`, tests (safe 100%, unsafe fails exactly its configured flaws). Then M10: README, SUBMISSION.md (placeholders for name/roll no./repo URL/SHA, <= 800 words), final numbers.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
- Held-out set, mock judge, from `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies; Critical-policy recall 1.000 except P15 = 0.400; weakest policies P15 (F1 0.571) and P19 (F1 0.714).
- This laptop, one core: Layers 1-2 ~235 calls/s; full pipeline with the mock judge ~205 calls/s; replay arrival-to-verdict p50 7 ms, p99 21 ms at 100 calls/s; demo ~40 s.
