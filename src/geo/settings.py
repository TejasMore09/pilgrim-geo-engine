"""Environment settings. Secrets are SecretStr, so they never appear in logs or reprs."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(os.environ.get("GEO_ROOT", Path(__file__).resolve().parents[2]))
CONFIG_DIR = ROOT / "config"
OUTPUT_DIR = ROOT / "output"


class MissingSettingError(RuntimeError):
    """A required environment variable is not set. The message names the variable, never a value."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    google_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    youtube_api_key: SecretStr | None = None
    database_url: SecretStr | None = None
    admin_token: SecretStr | None = None
    gh_dispatch_token: SecretStr | None = None

    github_repo: str = "TejasMore09/pilgrim-geo-engine"
    web_origin: str = "http://localhost:3000"

    # Checked against the official model lists on 2026-12-20 (see BUILD_LOG.md).
    extract_model: str = "gemini-3.5-flash-lite"
    draft_model: str = "gemini-3.8-flash"
    embed_model: str = "gemini-embedding-001"
    sov_gemini_model: str = "gemini-3.5-flash-lite"
    sov_groq_model: str = "openai/gpt-oss-120b"

    @field_validator(
        "google_api_key",
        "groq_api_key",
        "youtube_api_key",
        "database_url",
        "admin_token",
        "gh_dispatch_token",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value  # a pasted newline breaks headers

    def require(self, name: str) -> str:
        """Return a secret's value, or fail with a message that names the missing variable."""
        value = getattr(self, name)
        if value is None:
            raise MissingSettingError(f"{name.upper()} is not set")
        return value.get_secret_value() if isinstance(value, SecretStr) else str(value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
