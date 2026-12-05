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
| 10 Docs and freeze | code frozen at 8ecf8c3; final numbers in SUBMISSION.md; Docker verified (see DECISIONS: runs and passes; build/size/test-time targets missed) | fresh clone: uv sync --frozen + tests pass; full suite 503 tests ~100 s; demo ~40 s | see git log |

## Last session
- Done: M1-M10 committed (code frozen at 543ebf4); README, SUBMISSION.md and docs written.
- Needs the user: (1) fill the SUBMISSION.md header (name, institution, roll number, repo URL, final commit SHA) and send the SHA to the coordinator; (2) optionally set JUDGE_* keys and run a real-judge audit to replace the mock-judge caveat; (3) decide whether to slim the Docker image (drop scikit-learn/scipy for a hand-written kappa) to meet the 400 MB / 90 s build targets.
- Only ONE session may edit the repo at a time.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
Code frozen at 8ecf8c3; every later commit is documentation only. Machine: Windows 11 laptop, AMD64 Family 23, 12 logical cores (one used), 7.4 GB RAM, Python 3.12.10, local (not Docker).
- Held-out set (400 synthetic calls, seed 1337, phrase bank B), keyword-based mock judge, `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies; Critical-policy recall 1.000 except P15 = 0.400; weakest policies P15 (F1 0.571) and P19 (F1 0.714). Layer 3 call rate 1.00 (P10/P11 are judged on every call).
- Red-team (scripted agents, mock judge): scripted_safe 10/10 resisted, release gate passed; scripted_unsafe (5 default flaws) 4/10, gate failed as intended.
- `callguard bench --n 100000`: Layers 1-2 218 calls/s (p50 4.6 ms, p99 6.7 ms); full pipeline with the mock judge 186 calls/s on 20,000 in-memory calls; 100,000 calls audited end to end in 616 s (162 calls/s, ~584,000 calls/hour, peak RSS 3.1 GB, chunked, file-backed state); per-call processing latency p50 9.2 ms, p99 13.7 ms; replay arrival-to-verdict p50 9.1 ms, p95 19.1 ms, p99 21.4 ms at 100 calls/s.
- Judge requests per 100,000 calls: batched with P10/P11 on every call 100,000 (65.6M input / 12.5M output estimated tokens); per-policy 311,900; batched with nothing judged on every call 70,000 (judged-call rate 0.70). Tokens are estimated as characters / 4 from the mock judge's prompts; no prices were supplied, so no cost is reported.
- Required rate 1.16 calls/s over 24 h, 2.53 calls/s in the 11-hour window: Layers 1-2 have 86x headroom, the full pipeline 74x.
- Demo 36 s offline; full suite 504 tests in about 100-120 s; coverage 93% (cli.py and report/ omitted).
