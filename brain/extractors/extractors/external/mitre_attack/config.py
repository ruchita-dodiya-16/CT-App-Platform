from __future__ import annotations

import json
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class MitreAttackSettings(BaseSettings):
    """MITRE ATT&CK STIX bundle (``mitre/cti`` JSON export)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_MITRE_ATTACK_", extra="ignore")

    bundle_url: str = Field(
        default=(
            "https://raw.githubusercontent.com/mitre/cti/master/"
            "enterprise-attack/enterprise-attack.json"
        ),
        description="STIX 2.1 bundle JSON (enterprise matrix by default).",
    )
    exported_stix_types: list[str] = Field(
        default_factory=lambda: [
            "attack-pattern",
            "malware",
            "tool",
            "intrusion-set",
            "campaign",
            "course-of-action",
            "x-mitre-data-source",
            "x-mitre-data-component",
            "relationship",
        ],
    )
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)

    @field_validator("exported_stix_types", mode="before")
    @classmethod
    def _parse_types(cls, v: Any) -> list[str]:
        default_types = [
            "attack-pattern",
            "malware",
            "tool",
            "intrusion-set",
            "campaign",
            "course-of-action",
            "x-mitre-data-source",
            "x-mitre-data-component",
            "relationship",
        ]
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
