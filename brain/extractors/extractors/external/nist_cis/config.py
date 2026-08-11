from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class NistCisSettings(BaseSettings):
    """
    Dual-channel governance intel: NIST OSCAL machine-readable catalogs plus an
    optional CIS-aligned manifest URL (benchmarks, controls lists, …).
    """

    model_config = SettingsConfigDict(env_prefix="BRAIN_NIST_CIS_", extra="ignore")

    nist_catalog_url: str = Field(
        default=(
            "https://raw.githubusercontent.com/usnistgov/oscal-content/main/"
            "examples/catalog/json/basic-catalog.json"
        ),
        description="Primary NIST OSCAL JSON catalog (example or production catalog URL).",
    )
    cis_reference_url: str | None = Field(
        default=None,
        description="Optional CIS JSON/YAML manifest (operators typically host or license this).",
    )
    timeout_seconds: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
