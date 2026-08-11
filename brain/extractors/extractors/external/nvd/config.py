from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class NvdSettings(BaseSettings):
    """NIST NVD CVE API 2.0 (``/rest/json/cves/2.0``)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_NVD_", extra="ignore")

    base_url: str = Field(
        default="https://services.nvd.nist.gov",
        description="NVD API host (CVE JSON 2.0 path is appended by the client).",
    )
    api_key: str | None = Field(default=None, description="Optional NVD API key (higher rate limits).")
    results_per_page: int = Field(default=2000, ge=1, le=2000)
    timeout_seconds: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
