"""Layer 3: the LLM judge. Adding a provider means one new class registered under a name."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from callguard.config import JudgeSettings, clean_key
from callguard.judge.anthropic_backend import AnthropicBackend
from callguard.judge.base import JudgeBackend
from callguard.judge.budget import BudgetedJudge
from callguard.judge.cache import CachedJudgeBackend, JudgeCache
from callguard.judge.mock import MockJudge
from callguard.judge.openai_compat import OpenAICompatBackend

BackendFactory = Callable[[JudgeSettings], JudgeBackend]


def _openai(s: JudgeSettings) -> JudgeBackend:
    if not (s.base_url and s.model):
        raise ValueError("JUDGE_BACKEND=openai_compat needs JUDGE_BASE_URL and JUDGE_MODEL")
    if s.api_key and not clean_key(s.api_key):
        raise ValueError("JUDGE_API_KEY is still the placeholder: edit the .env file")
    return OpenAICompatBackend(s.base_url, s.model, clean_key(s.api_key), max_rpm=s.max_rpm)


def _anthropic(s: JudgeSettings) -> JudgeBackend:
    if not s.model:
        raise ValueError("JUDGE_BACKEND=anthropic needs JUDGE_MODEL")
    if not clean_key(s.api_key):
        raise ValueError("JUDGE_BACKEND=anthropic needs JUDGE_API_KEY: put your key in the .env file")
    return AnthropicBackend(s.model, clean_key(s.api_key))


REGISTRY: dict[str, BackendFactory] = {
    "mock": lambda s: MockJudge(),
    "openai_compat": _openai,
    "anthropic": _anthropic,
}


def register_backend(name: str, factory: BackendFactory) -> None:
    """Register a provider under ``name`` (selected with ``JUDGE_BACKEND``)."""
    REGISTRY[name] = factory


def build_backend(settings: JudgeSettings, cache_path: str | Path = "out/judge_cache.db") -> JudgeBackend:
    """Create the configured backend; real providers are wrapped in the response cache unless
    ``JUDGE_CACHE=off``. The mock backend bypasses the cache.

    Raises:
        ValueError: for an unknown backend name or missing provider settings.
    """
    if settings.backend not in REGISTRY:
        raise ValueError(f"unknown JUDGE_BACKEND {settings.backend!r}; known: {sorted(REGISTRY)}")
    backend = REGISTRY[settings.backend](settings)
    if settings.backend != "mock" and settings.max_requests > 0:
        backend = BudgetedJudge(backend, settings.max_requests)
    if settings.backend == "mock" or settings.cache.lower() == "off":
        return backend
    return CachedJudgeBackend(backend, JudgeCache(cache_path))
