from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class OwaspSettings(BaseSettings):
    """
    OWASP-aligned machine-readable artifact.

    Defaults to the CycloneDX SBOM JSON Schema maintained by the OWASP CycloneDX
    project; operators may point this at ASVS exports, Top 10 datasets, or
    internal mirrors.
    """

    model_config = SettingsConfigDict(env_prefix="BRAIN_OWASP_", extra="ignore")

    catalog_url: str = Field(
        default=(
            "https://raw.githubusercontent.com/CycloneDX/specification/master/"
            "schema/bom-1.5.schema.json"
        ),
        description="JSON (or JSON Schema) document URL for the OWASP feed.",
    )
    timeout_seconds: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
