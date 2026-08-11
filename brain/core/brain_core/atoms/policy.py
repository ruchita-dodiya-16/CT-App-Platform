"""Policy + ComplianceFramework atoms (OWASP/NIST/CIS/etc.)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class PolicyPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    summary: str
    body: str | None = None
    enforcement: Literal["block", "warn", "advisory"] = "warn"
    scope_path_glob: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    framework_ids: list[str] = Field(default_factory=list)  # ComplianceFrameworkAtom ids


class PolicyAtom(BaseAtom):
    type: Literal[AtomType.POLICY] = AtomType.POLICY
    payload: PolicyPayload  # type: ignore[assignment]


class ComplianceFrameworkPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal[
        "owasp_top10_web",
        "owasp_top10_api",
        "owasp_top10_llm",
        "nist_ssdf",
        "cis_controls",
        "iso_27001",
        "soc2",
        "pci_dss",
        "hipaa",
        "gdpr",
        "other",
    ]
    code: str  # e.g. "A01:2021", "PR.IP-7"
    name: str
    summary: str
    version: str | None = None
    references: list[str] = Field(default_factory=list)


class ComplianceFrameworkAtom(BaseAtom):
    type: Literal[AtomType.COMPLIANCE_FRAMEWORK] = AtomType.COMPLIANCE_FRAMEWORK
    payload: ComplianceFrameworkPayload  # type: ignore[assignment]


__all__ = [
    "ComplianceFrameworkAtom",
    "ComplianceFrameworkPayload",
    "PolicyAtom",
    "PolicyPayload",
]
