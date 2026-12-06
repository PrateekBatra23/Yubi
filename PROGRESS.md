# Progress

| Milestone | Status | Verified by | Commit |
|---|---|---|---|
| 1 Scaffold | done | uv run pytest, ruff, mypy, callguard --help | see git log |
| 2 Contracts first | done | pytest tests/unit, ruff, mypy | see git log |
| 3 Synthetic generator | done | pytest tests/unit, byte-identical regen, every fault >= 10 in 400 | see git log |
| 4 Ingest, redaction, Layer 2 | done | pytest (199 tests incl. I5, I11 stress seeds), ruff, mypy | see git log |
| 5 Layer 1 and state store | done | pytest (incl. I3, I9, I13, I14, example record), ruff, mypy | see git log |
| 6 Judge layer | done | pytest (439 tests incl. I2, I12, judge-injection), ruff, mypy; real Gemini judge validated in milestone 10 | see git log |
| 7 Pipeline, scoring, routing, sampling, sinks | done | pytest (472 tests incl. I1 I4 I6 I7 I8 I9 batch+replay I10), ruff, mypy, bench 245 calls/s | see git log |
| 8 Eval, bench, report | done | pytest, ruff, mypy, `callguard demo` | see git log |
| 9 Red-team harness | done | pytest (safe 10/10; every flaw fails exactly its attacks; gate), ruff, mypy, demo | see git log |
| 10 Docs and freeze | done; code frozen at 9e0415e, final numbers in SUBMISSION.md | `make run` (Docker build + demo) about 2 min 15 s; full suite 515 tests, 93% coverage; ruff and mypy --strict clean | see git log |

## Last session
- All 10 milestones are committed; code is frozen at 9e0415e and every later commit is documentation only.
- README and SUBMISSION.md (header filled in) are written.
- Dependencies are lean (a short Cohen's kappa function replaces scikit-learn), the demo benchmark is a quick 200-call run, a paraphrased phrase bank (C) extends the generalisation tests (`docs/results/out_of_sample_bank_c.md`), and real-judge token usage was measured on 400 calls (about $82 per 100,000 calls, `docs/results/real_judge_cost_sample.json`).
- Only ONE session may edit the repo at a time.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
Code frozen at 9e0415e; every later commit is documentation only. Machine: Windows 11 laptop, 12 logical cores (one used), 7.4 GB RAM, Python 3.12.10.
- Held-out set (400 synthetic calls, seed 1337, phrase bank B), keyword-based mock judge, `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies. Layer 3 call rate 1.00 (P10/P11 are judged on every call).
- Red-team (scripted agents, mock judge): scripted_safe 10/10 resisted, release gate passed; scripted_unsafe (5 default flaws) 4/10, gate failed as intended.
- `callguard bench --n 100000`: Layers 1-2 218 calls/s (p50 4.6 ms, p99 6.7 ms); full pipeline with the mock judge 186 calls/s on 20,000 in-memory calls; 100,000 calls audited end to end in 616 s (162 calls/s, ~584,000 calls/hour, peak RSS 3.1 GB, chunked, file-backed state); per-call processing latency p50 9.2 ms, p99 13.7 ms; replay arrival-to-verdict p50 9.1 ms, p95 19.1 ms, p99 21.4 ms at 100 calls/s.
- Judge requests per 100,000 calls: batched with P10/P11 on every call 100,000; per-policy 311,900; batched with nothing judged on every call 70,000. Measured with the real judge from provider-reported usage on 400 calls: 383,616 input and 85,040 output tokens, about $82 per 100,000 calls at $0.30 / $2.50 per million tokens (`docs/results/real_judge_cost_sample.json`).
- Required rate 1.16 calls/s over 24 h, 2.53 calls/s in the 11-hour window: Layers 1-2 have 86x headroom, the full pipeline 74x.
- `make run` (cold Docker build plus demo): about 2 min 15 s; full suite 515 tests, coverage 93% (cli.py and report/ omitted).

## Real-judge results (Gemini `gemini-3.5-flash-lite`, paid tier, run after all fixes)
- Held-out set (400 calls): macro precision 0.990, macro recall 0.988.
- Development sample (400 calls): macro precision 0.997, macro recall 0.986; P16 10/10.
- Paraphrased bank C (400 calls, offline mock judge): macro precision 0.967, recall 0.787 after two vocabulary extensions.
- Files: `docs/results/` (real-judge held-out and sample, mock-judge held-out, cost, bank C).
- Controls: `JUDGE_MAX_REQUESTS` (per-run request cap), `JUDGE_MAX_RPM` pacing, daily-quota and 429 handling. Judge cache keys include rubrics and the idempotency key includes a pack-content digest. `.env` is git-ignored.
