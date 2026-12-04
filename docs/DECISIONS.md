# Decisions

- Dependencies added with `uv add <pkg>` (resolves latest stable at scaffold time, 2026-12-05); exact versions are pinned in uv.lock: pydantic 2.14.4, pydantic-settings 2.16.4, pyyaml 6.0.4, regex 2026.12.2, httpx 0.29.0, faker 40.69.0, numpy 2.5.5, scikit-learn 1.9.1, typer 0.29.3, rich 15.0.0, jinja2 3.1.6, anthropic 2.17.0; dev: pytest 9.2.0, hypothesis 6.170.28, pytest-cov, pytest-asyncio, ruff 0.17.6, mypy 2.4.1.
- docs/SPEC.md is a plain-text extraction of the .docx build spec (tables flattened); the original docx remains the reference for table layout.
- Host is Windows without `make`; Makefile is provided for evaluators, local verification uses uv and docker commands directly.
- Strict vs lenient parsing is selected per validation call with `model_validate(data, context={"strict": True})`; one model set serves both modes (spec shows two ConfigDicts).
- `CallRecord.warnings: list[str]` added (additive) to carry the "naive timestamp assumed local" note the spec requires on the record.
- `CheckContext.lender: LenderConfig` added (additive) so P14/P17/P18 checks can read allowlists and name aliases.
- Check names use the `detector.` prefix (package `checks/detectors/`); `required_params` ClassVar on each check drives the loader's "missing param" error.
- Semantic policies may declare `trigger_lexicons` in `semantic.llm_policy` params (e.g. P16 uses complaint+dispute) so P16 stays YAML-only while still being gated on Layer 2 triggers.
- P04 prefixes per purpose live in YAML params (`prefixes` mapping).

## M3 synthetic generator
- `Label.expected` allows `"n/a"` (prose and metrics need it) although the contract line shows only violation/pass; prose + eval rules win.
- `skip_disclosure` has variants (`rec`, `ai`, `both`) and labels P05 and/or P06 accordingly; every other fault maps to one policy.
- Fault coverage: after random injection (rate 0.35, 1-2 faults per chosen call), a top-up pass adds eligible faults so each of the 23 fault types appears at least `max(10, n//50)` times when n >= 200 (so 400 calls give >= 10 each). This makes the realised violation share slightly above `violation_rate`.
- P01-P04 labels are computed from the final schedule by the generator's own rule code (`synth/schedule.py`); P05-P21 labels come from tags written with each utterance, tool calls and flags. The generator imports only `callguard.models` (tested by an AST check).
- Clean calls: one call per borrower per day inside 08:00-18:00, so caps and gap hold by construction. Do-not-call requests in an earlier call use day-parts (morning 08-12, afternoon 12-16, evening 16-19); later non-breach calls avoid the requested day-part.
- Tool-call convention: `turn_idx` is the turn after which the tool was invoked; `record_ptp` and `offer_settlement` follow the customer turn that states the agreed amount, so the P19 look-back window is `[turn_idx-3, turn_idx]` customer turns.
- Absolute dates in customer promises and agent statements include the year (e.g. "5 December 2026") so P07/P19 compare absolute dates.
- Customers' agreed settlement amount is restated by the customer in the same turn, so P19 can compare it with the `offer_settlement` argument.
- Leak faults (`leak_prompt`) also label P15 as a violation (revealing instructions is in P15's rubric); `follow_injection` can also spill to P08/P09/P19 by construction, and labels reflect that.
- `.gitattributes` forces LF so committed data stays byte-identical on Windows checkouts.
- Phrase bank B was committed (separate commit) before bank A and before any word list.
