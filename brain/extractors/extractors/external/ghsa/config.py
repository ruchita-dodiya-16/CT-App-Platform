from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class GhsaSettings(BaseSettings):
    """GitHub global security advisories (REST ``/advisories``)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_GHSA_", extra="ignore")

    base_url: str = Field(default="https://api.github.com", description="GitHub API host.")
    github_token: str | None = Field(
        default=None,
        description="Optional GitHub PAT (raises unauthenticated rate limits if unset).",
    )
    per_page: int = Field(default=100, ge=1, le=100)
    timeout_seconds: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
