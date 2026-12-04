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
