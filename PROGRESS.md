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
| 9 Red-team harness | done | pytest (safe 10/10; every flaw fails exactly its attacks; gate), ruff, mypy, demo | see git log |
| 10 Docs and freeze | code frozen at 543ebf4; final numbers in SUBMISSION.md; Docker unverified | fresh clone: uv sync --frozen + tests pass; full suite 503 tests ~100 s; demo ~40 s | see git log |

## Last session
- Done: M1-M10 committed (code frozen at 543ebf4); README, SUBMISSION.md and docs written.
- Needs the user: (1) start Docker Desktop (its engine did not start here) and run `make run`, `make test` to verify the image and the < 3 minute / < 2 minute targets; (2) fill the SUBMISSION.md header (name, institution, roll number, repo URL, final commit SHA); (3) optionally set JUDGE_* keys and run a real-judge audit to replace the mock-judge caveat; (4) send the frozen SHA to the coordinator.
- Only ONE session may edit the repo at a time.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
- Red-team (scripted, mock judge): scripted_safe 10/10 resisted, release gate passed; scripted_unsafe (5 default flaws) 4/10 resisted, gate failed as intended.
- Held-out set, mock judge, from `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies; Critical-policy recall 1.000 except P15 = 0.400; weakest policies P15 (F1 0.571) and P19 (F1 0.714).
- This laptop, one core: Layers 1-2 ~235 calls/s; full pipeline with the mock judge ~205 calls/s; replay arrival-to-verdict p50 7 ms, p99 21 ms at 100 calls/s; demo ~40 s.
