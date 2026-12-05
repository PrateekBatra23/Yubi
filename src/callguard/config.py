"""Runtime configuration: CLI flag > environment variable > YAML > code default."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Environment-driven settings (prefix ``CALLGUARD_`` except the JUDGE_* variables)."""

    model_config = SettingsConfigDict(env_prefix="CALLGUARD_", extra="ignore")

    lexicon_dir: Path = ROOT / "lexicons"
    policy_path: Path = ROOT / "policies" / "rbi_recovery_v1.yaml"
    out_dir: Path = Path("out")


def get_settings() -> Settings:
    """Return settings read from the environment."""
    return Settings()


class JudgeSettings(BaseSettings):
    """Layer 3 settings from the JUDGE_* environment variables (see ``.env.example``)."""

    # The process environment wins over the project's .env file; init arguments win over both.
    model_config = SettingsConfigDict(env_prefix="JUDGE_", extra="ignore", env_file=ROOT / ".env",
                                      env_file_encoding="utf-8")

    backend: str = "mock"
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    cache: str = "on"  # "off" disables the response cache
    mode: str = "batched"  # "per_policy" sends one request per policy
    max_policies_per_request: int = 6
    min_confidence: float = 0.5
    timeout_s: float = 20.0
    concurrency: int = 16
    max_requests: int = 0  # hard cap on real requests per run (0 = no cap)
    max_rpm: int = 0  # requests per minute the provider allows (0 = no pacing)


PLACEHOLDER_KEY = "PUT-YOUR-KEY-HERE"


def clean_key(key: str | None) -> str | None:
    """The API key, or None when it is empty or still the placeholder from ``.env``."""
    if not key or key.strip() in ("", PLACEHOLDER_KEY):
        return None
    return key.strip()


def get_judge_settings() -> JudgeSettings:
    """Return judge settings read from the environment."""
    return JudgeSettings()
