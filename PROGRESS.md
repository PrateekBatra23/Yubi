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
| 10 Docs and freeze | not started | | |

## Last session
- Done and committed: M1-M9 (red-team harness with scripted safe/unsafe agents, 10 attacks, scorecard and release gate; the demo and report include it).
- Open problems: Docker daemon was down (Docker build / `make run` timing unverified); no `make` on this host; real-LLM audit skipped (no key). Only ONE session may edit the repo at a time.
- Next step: M10 docs and freeze: README.md (summary, `make run`, input formats, audit your own data, architecture text diagram, CLI table, judge env vars, how to add a policy with a YAML example, test command and invariant list, link to SUBMISSION.md), SUBMISSION.md (8 sections, <= 800 words, placeholders for name / roll number / repo URL / commit SHA), docs/AI_AUDIT_LOG.md is current, final numbers from `callguard demo`, scripts/llm_augment.py exists, full-suite + lint + mypy green, Docker checks if the daemon is up (`docker build`, `make run` < 3 min, `make test`).

## Latest numbers (copied from out/eval.json and out/bench.json, never estimated)
- Red-team (scripted, mock judge): scripted_safe 10/10 resisted, release gate passed; scripted_unsafe (5 default flaws) 4/10 resisted, gate failed as intended.
- Held-out set, mock judge, from `callguard demo`: macro precision 1.000, macro recall 0.950 over 21 policies; Critical-policy recall 1.000 except P15 = 0.400; weakest policies P15 (F1 0.571) and P19 (F1 0.714).
- This laptop, one core: Layers 1-2 ~235 calls/s; full pipeline with the mock judge ~205 calls/s; replay arrival-to-verdict p50 7 ms, p99 21 ms at 100 calls/s; demo ~40 s.
