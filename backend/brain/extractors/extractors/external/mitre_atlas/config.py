from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MitreAtlasSettings(BaseSettings):
    """MITRE ATLAS machine-readable export (YAML distribution)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_MITRE_ATLAS_", extra="ignore")

    atlas_yaml_url: str = Field(
        default=(
            "https://raw.githubusercontent.com/mitre-atlas/atlas-data/main/dist/ATLAS.yaml"
        ),
        description="Primary ATLAS YAML artifact (full matrix export).",
    )
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
