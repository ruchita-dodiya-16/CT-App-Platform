from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class EpssSettings(BaseSettings):
    """FIRST EPSS public data API."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_EPSS_", extra="ignore")

    base_url: str = Field(default="https://api.first.org/data/v1", description="FIRST data API base path.")
    api_key: str | None = Field(default=None, description="Optional FIRST API key (higher rate limits).")
    page_limit: int = Field(default=100, ge=1, le=100)
    timeout_seconds: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
