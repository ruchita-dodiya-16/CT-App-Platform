from __future__ import annotations

import json
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class MitreCapecSettings(BaseSettings):
    """MITRE CAPEC STIX export (``mitre/cti``)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_MITRE_CAPEC_", extra="ignore")

    bundle_url: str = Field(
        default="https://raw.githubusercontent.com/mitre/cti/master/capec/2.1/stix-capec.json",
        description="STIX 2.1 CAPEC bundle JSON.",
    )
    exported_stix_types: list[str] = Field(
        default_factory=lambda: [
            "attack-pattern",
            "course-of-action",
            "relationship",
        ],
    )
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)

    @field_validator("exported_stix_types", mode="before")
    @classmethod
    def _parse_types(cls, v: Any) -> list[str]:
        default_types = ["attack-pattern", "course-of-action", "relationship"]
        if v is None or v == "":
            return list(default_types)
        if isinstance(v, str):
            parsed = json.loads(v)
            if not isinstance(parsed, list):
                raise ValueError("exported_stix_types JSON must be an array of strings")
            return [str(x) for x in parsed]
        if isinstance(v, list):
            return [str(x) for x in v]
        raise TypeError("exported_stix_types must be a list or JSON string")
