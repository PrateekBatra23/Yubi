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
