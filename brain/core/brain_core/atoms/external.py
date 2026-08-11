"""ExternalIntelAtom — single atom type for OSV / NVD / GHSA / etc."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.threat import Severity
from brain_core.atoms.types import AtomType


class ExternalIntelPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["osv", "cve", "ghsa", "advisory", "other"] = "cve"
    external_id: str  # CVE-YYYY-NNNN, GHSA-xxxx, OSV id, etc.
    title: str
    summary: str
    severity: Severity = "medium"
    cvss_score: Annotated[float, Field(ge=0.0, le=10.0)] | None = None
    cvss_vector: str | None = None
    affected_packages: list[dict[str, str]] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    published_at: str | None = None
    modified_at: str | None = None


class ExternalIntelAtom(BaseAtom):
    type: Literal[AtomType.EXTERNAL_INTEL] = AtomType.EXTERNAL_INTEL
    payload: ExternalIntelPayload  # type: ignore[assignment]


__all__ = ["ExternalIntelAtom", "ExternalIntelPayload"]
