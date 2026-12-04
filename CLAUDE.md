# CallGuard — instructions for Claude Code

Spec: docs/SPEC.md (source of truth). Progress: PROGRESS.md (read first, update last).

## Commands
- Install: uv sync
- Unit tests: uv run pytest tests/unit -q
- All tests: uv run pytest -q
- Lint/types: uv run ruff check src tests && uv run mypy src
- Demo (local): uv run callguard demo
- Demo (Docker, as evaluators run it): make run

## Rules
- Work on the next unfinished milestone in PROGRESS.md only.
- Contracts in src/callguard/models.py are fixed; change them only if the spec changes, and note it in docs/DECISIONS.md.
- Spec conflicts: data contracts and invariant tests beat prose; prose beats examples. Record the choice in docs/DECISIONS.md and continue.
- No policy IDs, phrases or thresholds as literals in check code. No unredacted text in logs.
- Never read data/heldout to tune anything.
- Never weaken, skip or delete a test to make it pass.
- When an AI-generated piece of code turns out wrong, add an entry to docs/AI_AUDIT_LOG.md.
- Finish every session by updating PROGRESS.md and committing.
- Never add Claude (or any AI) as a co-author or attribution line in commit messages or PR descriptions. Commits carry only the user as author.
