# Progress

| Milestone | Status | Verified by | Commit |
|---|---|---|---|
| 1 Scaffold | done locally (Docker build pending, daemon down) | uv run pytest, ruff, mypy, callguard --help | see git log |
| 2 Contracts first | done | pytest tests/unit, ruff, mypy | see git log |
| 3 Synthetic generator | done | pytest tests/unit, byte-identical regen, every fault >= 10 in 400 | see git log |
| 4 Ingest, redaction, Layer 2 | done | pytest (199 tests incl. I5, I11 stress seeds), ruff, mypy | see git log |
| 5 Layer 1 and state store | done | pytest (incl. I3, I9, I13, I14, example record), ruff, mypy | see git log |
| 6 Judge layer | not started | | |
| 7 Pipeline, scoring, routing, sampling, sinks | not started | | |
| 8 Eval, bench, report | not started | | |
| 9 Red-team harness | not started | | |
| 10 Docs and freeze | not started | | |

## Last session
- Done and committed: M1-M5 (scaffold, contracts, generator + data, ingest/redaction/Layer 2, state stores + Layer 1 + invariants I3/I9/I13/I14).
- Decisions: see docs/DECISIONS.md (M1-M5 sections).
- Open problems: Docker daemon was down (Docker build/make run unverified); no `make` on this Windows host; Layers 1-2 measured ~160 calls/s cold, need >= 200 (profile in M7/M8, reuse check instances).
- Next step: M6 judge layer (judge/base.py protocol + models, mock, openai_compat, anthropic backend, prompts with nonce delimiters, validation and fail-closed rules, cache, tests/fakes.py FaultyJudge and RecordingJudge, semantic.llm_policy check, invariants I2 and I12, judge-injection adversarial test). Never run dev scripts on data/heldout.

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
