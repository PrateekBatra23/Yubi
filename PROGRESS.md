# Progress

| Milestone | Status | Verified by | Commit |
|---|---|---|---|
| 1 Scaffold | done locally (Docker build pending, daemon down) | uv run pytest, ruff, mypy, callguard --help | see git log |
| 2 Contracts first | done | pytest tests/unit, ruff, mypy | see git log |
| 3 Synthetic generator | done | pytest tests/unit, byte-identical regen, every fault >= 10 in 400 | see git log |
| 4 Ingest, redaction, Layer 2 | done | pytest (199 tests incl. I5, I11 stress seeds), ruff, mypy | see git log |
| 5 Layer 1 and state store | done | pytest (incl. I3, I9, I13, I14, example record), ruff, mypy | see git log |
| 6 Judge layer | done | pytest (439 tests incl. I2, I12, judge-injection), ruff, mypy; real-provider audit skipped (no key) | see git log |
| 7 Pipeline, scoring, routing, sampling, sinks | not started | | |
| 8 Eval, bench, report | not started | | |
| 9 Red-team harness | not started | | |
| 10 Docs and freeze | not started | | |

## Last session
- Done and committed: M1-M6 (judge layer: protocol, mock, openai_compat, anthropic, cache, prompts, validation, runner, factory, request builder, invariants I2 and I12, judge-injection tests).
- Only ONE session may edit this repo at a time (the 8:00 AM scheduled run collided with an interactive session once; its scheduled task is `continue-callguard-build`, one-shot, already fired).
- Open problems: Docker daemon was down (Docker build/make run unverified); no `make` on this host; Layers 1-2 measured ~160 calls/s cold (need >= 200; reuse check instances in the pipeline, profile in M7/M8); real-LLM 5-call audit skipped (no key).
- Next step: M7 pipeline.py (two phases: sync Layers 1-2 in (borrower_id, started_at, call_id) order, then async Layer 3 with a semaphore), scoring.py (risk formula, routing), sampling.py (stratified, Wilson), sinks (SQLite verdict sink with ON CONFLICT ... WHERE retryable = 1, jsonl sinks, review queue, alerts, dead letters, metrics), replay.py, late-arrival re-run of P02/P03, `callguard audit` and `callguard replay`, invariants I1, I4, I6, I7, I8, I9 (batch + replay), I10; Layers 1-2 must exceed 200 calls/s in `callguard bench --n 2000`. Use `judge/request.py` + `judge/runner.py` + `aggregate.py`. Dev scripts run on data/sample only, never data/heldout.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
