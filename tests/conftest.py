"""Pytest configuration: Hypothesis profiles (CI is derandomised with 200 examples)."""

import os

from hypothesis import HealthCheck, settings

settings.register_profile("default", max_examples=100, deadline=None,
                          suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.register_profile("ci", max_examples=200, derandomize=True, deadline=None,
                          suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.register_profile("stress", max_examples=3000, deadline=None,
                          suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
# Tests never call a real LLM, whatever the developer's .env says (environment variables win over .env).
os.environ["JUDGE_BACKEND"] = "mock"
for _k in ("JUDGE_MODEL", "JUDGE_BASE_URL", "JUDGE_API_KEY"):
    os.environ[_k] = ""  # an empty variable overrides whatever the .env file says
for _k, _default in (("JUDGE_MAX_REQUESTS", "0"), ("JUDGE_MAX_RPM", "0"), ("JUDGE_CONCURRENCY", "16"),
                   ("JUDGE_TIMEOUT_S", "20"), ("JUDGE_MODE", "batched"), ("JUDGE_CACHE", "on")):
    os.environ[_k] = _default
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))
