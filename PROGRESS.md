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
| 8 Eval, bench, report | not started | | |
| 9 Red-team harness | not started | | |
| 10 Docs and freeze | not started | | |

## Last session
- Done and committed: M1-M7 (pipeline, scoring/routing, sampling, sinks, replay, `callguard audit`/`replay`/`bench`, invariants I1-I14 except the Docker run).
- Layers 1-2: ~245 calls/s (target 200). Dev results on data/sample are strong; the keyword-based mock judge is weak on P15 (recall 0.40) and P19 (0.56); real numbers come from `callguard eval` on data/heldout in the demo.
- Open problems: Docker daemon was down (Docker build/make run unverified); no `make` on this host; real-LLM audit skipped (no key). Only ONE session may edit the repo at a time.
- Next step: M8 eval (metrics.py: per-policy P/R/F1, kappa, macro, Layer 3 call rate; `callguard eval`), full `callguard bench` (+ cost model, batched vs per_policy, tracemalloc, 100k run), HTML report (report/render.py + template, inline CSS, evidence highlights, Wilson intervals), `callguard report`, `callguard demo` (delete out/, audit heldout, eval, audit external_examples, replay 200, bench --n 2000, redteam placeholder until M9, render report). Never use data/heldout to tune.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
