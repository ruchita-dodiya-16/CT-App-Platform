from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MitreD3fendSettings(BaseSettings):
    """
    D3FEND ontology artifact.

    MITRE publishes RDF/OWL/JSON-LD in multiple shapes; operators should pin a
    stable ``artifact_url`` (for example a tagged GitHub ``raw`` asset).
    """

    model_config = SettingsConfigDict(env_prefix="BRAIN_MITRE_D3FEND_", extra="ignore")

    artifact_url: str = Field(
        default="",
        description="HTTP(S) URL to an ontology artifact (JSON-LD, Turtle, OWL/XML, …).",
    )
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_retries: int = Field(default=4, ge=1, le=10)
