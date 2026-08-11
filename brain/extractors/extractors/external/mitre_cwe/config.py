from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MitreCweSettings(BaseSettings):
    """MITRE CWE catalog (XML inside the official ``cwec`` ZIP)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_MITRE_CWE_", extra="ignore")

    cwec_zip_url: str = Field(
        default="https://cwe.mitre.org/data/xml/cwec_latest.xml.zip",
        description="Official CWE XML export (ZIP).",
    )
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
