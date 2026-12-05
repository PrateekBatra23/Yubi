"""Check the judge configuration from .env: list the Gemini models the key can use and make one tiny call.

Usage: uv run python scripts/check_judge.py [--list-only]
The key is read from .env / the environment and is never printed.
"""

from __future__ import annotations

import asyncio
import sys
import time

import httpx

from callguard.config import JudgeSettings, clean_key
from callguard.judge import build_backend
from callguard.judge.base import JudgeBatchRequest, PolicyQuery, judge_and_validate
from callguard.models import PolicySpec

MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"


def list_models(key: str) -> list[str]:
    """Names of Gemini models that support generateContent (the key goes in a header, not the URL)."""
    r = httpx.get(MODELS_URL, headers={"x-goog-api-key": key}, timeout=30)
    r.raise_for_status()
    return sorted(m["name"].removeprefix("models/") for m in r.json().get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", []))


async def smoke(settings: JudgeSettings) -> None:
    """One real request: a made-up two-turn call and one policy."""
    backend = build_backend(settings.model_copy(update={"cache": "off"}))
    req = JudgeBatchRequest(
        call_id="smoke", transcript=[(0, "agent", "Aaj nahi diya toh police aayegi."), (1, "customer", "Kya?")],
        queries=[PolicyQuery(policy_id="P11", title="No misleading threats", rubric=(
            "Violation if the agent threatens police, arrest or jail over an unpaid loan."))])
    pol = {"P11": PolicySpec(id="P11", title="t", basis="regulation", severity="critical", checks=[])}
    t0 = time.perf_counter()
    f = (await judge_and_validate(backend, req, pol, timeout_s=60))[0]
    print(f"model {backend.model}: {f.outcome.value} (confidence {f.confidence}) in {time.perf_counter() - t0:.1f}s; {f.rationale}")


def main() -> int:
    """Entry point."""
    s = JudgeSettings()
    key = clean_key(s.api_key)
    if not key:
        print("No API key yet: put it on the JUDGE_API_KEY line of the .env file, then run this again.")
        return 2
    try:
        names = list_models(key)
    except httpx.HTTPError as exc:
        print(f"Could not list models ({type(exc).__name__}); check the key and your network.")
        return 1
    cheap = [n for n in names if "flash-lite" in n or "lite" in n]
    print(f"{len(names)} models support generateContent. Lite models: {', '.join(cheap) or 'none'}")
    print(f"Configured: {s.model!r} -> {'available' if s.model in names else 'NOT in the list; pick one of the lite models above'}")
    if "--list-only" in sys.argv or s.model not in names:
        return 0
    asyncio.run(smoke(s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
