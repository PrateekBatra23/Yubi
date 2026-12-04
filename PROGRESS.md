# Progress

| Milestone | Status | Verified by | Commit |
|---|---|---|---|
| 1 Scaffold | done locally (Docker build pending, daemon down) | uv run pytest, ruff, mypy, callguard --help | see git log |
| 2 Contracts first | done | pytest tests/unit, ruff, mypy | see git log |
| 3 Synthetic generator | done | pytest tests/unit, byte-identical regen, every fault >= 10 in 400 | see git log |
| 4 Ingest, redaction, Layer 2 | done | pytest (199 tests incl. I5, I11 stress seeds), ruff, mypy | see git log |
| 5 Layer 1 and state store | not started | | |
| 6 Judge layer | not started | | |
| 7 Pipeline, scoring, routing, sampling, sinks | not started | | |
| 8 Eval, bench, report | not started | | |
| 9 Red-team harness | not started | | |
| 10 Docs and freeze | not started | | |

## Last session
- Done: scaffold started
- Decisions made (also in docs/DECISIONS.md): see docs/DECISIONS.md
- Open problems: Docker daemon not yet verified; make not installed on this Windows host
- Next step: finish M1 verification

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
