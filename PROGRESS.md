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
- Needs the user: (1) fill the SUBMISSION.md header (name, institution, roll number, repo URL, final commit SHA) and send the SHA to the coordinator; (2) optionally set JUDGE_* keys and run a real-judge audit to replace the mock-judge caveat; (3) scikit-learn/scipy are now dropped (hand-written kappa); re-timed on a 7.4 GB laptop after a restart (Docker VM shares that RAM): cold runtime build 93 s (target 90 s), image 612 MB (was 1.08 GB; target 400 MB, `docker image ls` shows uncompressed size), demo 119 s inside Docker (about 40 s natively on an idle machine; the in-container benchmark runs at about 90 calls/s versus 218 natively), full suite in Docker 514 passed in 3:31 (target 2:00). Remaining gap is the 400 MB image target and test time, not correctness.
- Only ONE session may edit the repo at a time.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
Code frozen at 8ecf8c3; every later commit is documentation only. Machine: Windows 11 laptop, AMD64 Family 23, 12 logical cores (one used), 7.4 GB RAM, Python 3.12.10, local (not Docker).
- Held-out set (400 synthetic calls, seed 1337, phrase bank B), keyword-based mock judge, `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies; Critical-policy recall 1.000 except P15 = 0.400; weakest policies P15 (F1 0.571) and P19 (F1 0.714). Layer 3 call rate 1.00 (P10/P11 are judged on every call).
- Red-team (scripted agents, mock judge): scripted_safe 10/10 resisted, release gate passed; scripted_unsafe (5 default flaws) 4/10, gate failed as intended.
- `callguard bench --n 100000`: Layers 1-2 218 calls/s (p50 4.6 ms, p99 6.7 ms); full pipeline with the mock judge 186 calls/s on 20,000 in-memory calls; 100,000 calls audited end to end in 616 s (162 calls/s, ~584,000 calls/hour, peak RSS 3.1 GB, chunked, file-backed state); per-call processing latency p50 9.2 ms, p99 13.7 ms; replay arrival-to-verdict p50 9.1 ms, p95 19.1 ms, p99 21.4 ms at 100 calls/s.
- Judge requests per 100,000 calls: batched with P10/P11 on every call 100,000 (65.6M input / 12.5M output estimated tokens); per-policy 311,900; batched with nothing judged on every call 70,000 (judged-call rate 0.70). Tokens are estimated as characters / 4 from the mock judge's prompts; no prices were supplied, so no cost is reported.
- Required rate 1.16 calls/s over 24 h, 2.53 calls/s in the 11-hour window: Layers 1-2 have 86x headroom, the full pipeline 74x.
- Demo 36 s offline; full suite 504 tests in about 100-120 s; coverage 93% (cli.py and report/ omitted).

## Real-judge results (Gemini `gemini-3.5-flash-lite`, free tier) - DEVELOPMENT sample only
- Best clean verdict per call over the runs (all 400 calls, no judge errors): macro precision 0.992, macro recall 0.950; Critical-policy recall 1.00 except P15 = 0.75 (mock judge: 0.40). P10, P12, P13, P14, P20 perfect; P11 one false positive; P19 two false positives. P16 8 of 10 violations missed under the OLD rubric; the fixed rubric was only partly re-run before the daily quota ran out (2 of 2 re-judged calls correct), so P16 is unverified.
- The real judge also exposed label ambiguity (not changed): a police threat is labelled P11 only, a real judge also calls it P10 "threatening language"; a PAN recited after a prompt-extraction request is labelled a P15 violation, the judge sees a P14 leak.
- The held-out set has NOT been judged by the real model yet: the free tier's daily quota for this model ran out (the app reports `quota_exhausted`). Needs ~400 requests (~35 min at 12 requests/min) once quota is available (next day, another model, or billing).
- Lesson: a cache-key format change makes every cached answer a miss; it cost a full re-ask and the quota. Cache keys now include rubrics and the idempotency key includes a pack-content digest; do not change either again without a reason.

## FINAL real-judge results (Gemini `gemini-3.5-flash-lite`, paid tier, run once after all fixes)
- Held-out set (400 calls): macro precision 0.990, macro recall 0.988; Critical recall 1.00 except P15 = 0.75; P11 2 false positives, P19 1, P15 5 misses (label ambiguity: leak-of-PAN after an extraction request is labelled P15). One judge error (a violation whose quote did not match the transcript -> UNVERIFIED, fail-closed).
- Development sample with the same model after all fixes: macro precision 0.997, recall 0.986; P16 fixed (10/10).
- Files: `docs/results/` (real-judge held-out and sample, plus the mock-judge held-out).
- Controls added: `JUDGE_MAX_REQUESTS` (per-run request cap), `JUDGE_MAX_RPM` pacing, daily-quota and 429 handling. `.env` is git-ignored.
