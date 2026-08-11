from __future__ import annotations

import json
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class OsvSettings(BaseSettings):
    """OSV REST API (query + vulnerability lookup)."""

    model_config = SettingsConfigDict(env_prefix="BRAIN_OSV_", extra="ignore")

    base_url: str = Field(default="https://api.osv.dev", description="OSV API host.")
    package_queries: list[dict[str, Any]] = Field(
        default_factory=list,
        description="``/v1/query`` POST bodies (package coordinates) to poll on each tick.",
    )
    timeout_seconds: float = Field(default=60.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)

    @field_validator("package_queries", mode="before")
    @classmethod
    def _parse_queries(cls, v: Any) -> list[dict[str, Any]]:
        if v is None or v == "":
            return []
        if isinstance(v, str):
            parsed = json.loads(v)
            if not isinstance(parsed, list):
                raise ValueError("BRAIN_OSV_PACKAGE_QUERIES must be a JSON array")
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
        raise TypeError("package_queries must be list or JSON string")
