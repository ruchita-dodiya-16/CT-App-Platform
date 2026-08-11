from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CisaKevSettings(BaseSettings):
    """CISA Known Exploited Vulnerabilities public JSON feed."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_CISA_KEV_", extra="ignore")

    catalog_url: str = Field(
        default=(
            "https://www.cisa.gov/sites/default/files/feeds/"
            "known_exploited_vulnerabilities.json"
        ),
        description="Public KEV JSON URL (single snapshot).",
    )
    timeout_seconds: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
