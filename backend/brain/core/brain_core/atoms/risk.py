"""Risk-extension atoms — SecretLeak / License / Sbom / DataClassification /
PolicyException.

These extend the existing security universe (Threat / CWE / MITRE ...)
with the supply-chain + data-governance dimensions that compliance and
PR-comment surfaces require. They are produced by ``scan_extractor``
(Snyk / Semgrep / GitGuardian / Trivy etc.) and the docs pipeline.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.threat import Severity
from brain_core.atoms.types import AtomType


class SecretLeakPayload(BaseModel):
    """A leaked secret detected in code / config / logs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    secret_kind: Literal[
        "aws_access_key",
        "aws_secret_key",
        "gcp_service_account",
        "azure_credential",
        "github_token",
        "slack_token",
        "stripe_key",
        "openai_key",
        "private_key",
        "jwt",
        "generic_password",
        "generic_token",
        "other",
    ] = "other"
    severity: Severity = "critical"
    repo: str | None = None
    path: str | None = None
    line: int | None = None
    commit_sha: str | None = None
    branch: str | None = None
    detector: Literal[
        "gitguardian", "trufflehog", "github_secret_scanning", "internal", "other"
    ] = "github_secret_scanning"
    masked_value: str | None = None  # e.g. "AKIA...REDACTED"
    state: Literal["open", "revoked", "false_positive", "wont_fix"] = "open"
    detected_at: str
    detected_url: str | None = None
    summary: str | None = None


class SecretLeakAtom(BaseAtom):
    type: Literal[AtomType.SECRET_LEAK] = AtomType.SECRET_LEAK
    payload: SecretLeakPayload  # type: ignore[assignment]


class LicensePayload(BaseModel):
    """A license attribution for a dependency or build artifact."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    spdx_id: str  # e.g. "MIT", "AGPL-3.0", "GPL-2.0-only"
    name: str | None = None
    package_name: str | None = None
    package_version: str | None = None
    ecosystem: Literal[
        "pypi", "npm", "go", "cargo", "maven", "rubygems", "nuget", "container", "other"
    ] = "pypi"
    category: Literal[
        "permissive", "weak_copyleft", "strong_copyleft", "network_copyleft", "proprietary", "unknown"
    ] = "unknown"
    risk: Literal["low", "medium", "high", "critical"] = "low"
    allowed: bool | None = None  # per-org policy decision
    repo: str | None = None
    source: Literal["snyk", "fossa", "syft", "trivy", "github_dependency_graph", "other"] = (
        "syft"
    )
    references: list[str] = Field(default_factory=list)


class LicenseAtom(BaseAtom):
    type: Literal[AtomType.LICENSE] = AtomType.LICENSE
    payload: LicensePayload  # type: ignore[assignment]


class SbomComponent(BaseModel):
    """One component inside an Sbom payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    version: str
    ecosystem: str
    purl: str | None = None
    license_ids: list[str] = Field(default_factory=list)


class SbomPayload(BaseModel):
    """A Software Bill of Materials for a repo / artifact."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    version: str | None = None
    repo: str | None = None
    build_artifact_id: str | None = None
    format: Literal["cyclonedx", "spdx", "syft_json", "other"] = "cyclonedx"
    component_count: int = 0
    components_sample: list[SbomComponent] = Field(default_factory=list)
    generator: Literal["syft", "trivy", "cdxgen", "internal", "other"] = "syft"
    digest: str | None = None
    captured_at: str | None = None


class SbomAtom(BaseAtom):
    type: Literal[AtomType.SBOM] = AtomType.SBOM
    payload: SbomPayload  # type: ignore[assignment]


class DataClassificationPayload(BaseModel):
    """A data classification tag for a service / path / column."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    classification: Literal["public", "internal", "confidential", "restricted", "regulated"]
    categories: list[
        Literal["pii", "phi", "pci", "financial", "secret", "trade_secret", "other"]
    ] = Field(default_factory=list)
    summary: str | None = None
    scope: Literal["service", "repo", "path", "table", "column", "topic"] = "service"
    scope_value: str
    legal_basis: str | None = None
    retention_days: int | None = None
    owner: str | None = None
    source: Literal["manual", "policy_engine", "scanner", "discovery", "other"] = "manual"


class DataClassificationAtom(BaseAtom):
    type: Literal[AtomType.DATA_CLASSIFICATION] = AtomType.DATA_CLASSIFICATION
    payload: DataClassificationPayload  # type: ignore[assignment]


class PolicyExceptionPayload(BaseModel):
    """A time-bounded waiver of a PolicyAtom for a scope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str  # PolicyAtom.id
    scope: Literal["org", "repo", "service", "path", "user"] = "repo"
    scope_value: str
    reason: str
    requested_by: str  # PersonAtom handle
    approved_by: str | None = None
    state: Literal["pending", "approved", "denied", "expired", "revoked"] = "pending"
    starts_at: str
    expires_at: str
    review_url: str | None = None
    risk_acknowledged: bool = False


class PolicyExceptionAtom(BaseAtom):
    type: Literal[AtomType.POLICY_EXCEPTION] = AtomType.POLICY_EXCEPTION
    payload: PolicyExceptionPayload  # type: ignore[assignment]


__all__ = [
    "DataClassificationAtom",
    "DataClassificationPayload",
    "LicenseAtom",
    "LicensePayload",
    "PolicyExceptionAtom",
    "PolicyExceptionPayload",
    "SbomAtom",
    "SbomComponent",
    "SbomPayload",
    "SecretLeakAtom",
    "SecretLeakPayload",
]
