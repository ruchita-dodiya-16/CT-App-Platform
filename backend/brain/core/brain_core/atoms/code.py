"""Code atoms — `CodeAtom`, `FunctionAtom`, `ImportAtom`, `RepoAtom`,
`DependencyAtom`. Plus architecture atoms (Service / DataStore / TrustBoundary)
live in `architecture.py` for clarity.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class CodePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str
    path: str
    language: str | None = None
    commit_sha: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    summary: str | None = None
    snippet: str | None = None  # truncated; full content lives in MinIO if needed


class CodeAtom(BaseAtom):
    type: Literal[AtomType.CODE] = AtomType.CODE
    payload: CodePayload  # type: ignore[assignment]


class FunctionPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str
    path: str
    name: str
    signature: str | None = None
    line_start: int
    line_end: int
    language: str
    is_async: bool = False
    is_exported: bool = False
    docstring: str | None = None


class FunctionAtom(BaseAtom):
    type: Literal[AtomType.FUNCTION] = AtomType.FUNCTION
    payload: FunctionPayload  # type: ignore[assignment]


class ImportPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str
    path: str
    module: str
    symbol: str | None = None
    line: int


class ImportAtom(BaseAtom):
    type: Literal[AtomType.IMPORT] = AtomType.IMPORT
    payload: ImportPayload  # type: ignore[assignment]


class RepoPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    provider: Literal["github", "azure_devops", "gitlab", "bitbucket", "other"]
    url: str
    default_branch: str = "main"
    primary_language: str | None = None
    summary: str | None = None
    visibility: Literal["public", "private", "internal"] = "private"


class RepoAtom(BaseAtom):
    type: Literal[AtomType.REPO] = AtomType.REPO
    payload: RepoPayload  # type: ignore[assignment]


class DependencyPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ecosystem: Literal[
        "pypi", "npm", "maven", "gradle", "go", "cargo", "rubygems", "nuget", "other"
    ]
    name: str
    version: str
    purl: str | None = None  # Package URL spec
    repo: str | None = None
    path: str | None = None  # manifest path, e.g. requirements.txt
    direct: bool = True
    license: str | None = None


class DependencyAtom(BaseAtom):
    type: Literal[AtomType.DEPENDENCY] = AtomType.DEPENDENCY
    payload: DependencyPayload  # type: ignore[assignment]
    # Linker target: intel_overlay_linker draws DependencyAtom -> ExternalIntelAtom
    # (CVE/GHSA/EPSS/KEV).


# ---------------------------------------------------------------------------
# Architecture atoms (kept here to keep `architecture.py` lightweight).
# Linkers can use ServicePayload.path for OWNED_BY resolution.
# ---------------------------------------------------------------------------


class ServicePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    repo: str | None = None
    path: str | None = None
    language: str | None = None
    runtime: str | None = None
    summary: str | None = None
    tier: Literal["edge", "internal", "data", "control"] = "internal"


class ServiceAtom(BaseAtom):
    type: Literal[AtomType.SERVICE] = AtomType.SERVICE
    payload: ServicePayload  # type: ignore[assignment]


class DataStorePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    kind: Literal["postgres", "mysql", "mongo", "redis", "kafka", "s3", "neo4j", "other"]
    contains_pii: bool = False
    encryption_at_rest: bool = True
    summary: str | None = None


class DataStoreAtom(BaseAtom):
    type: Literal[AtomType.DATA_STORE] = AtomType.DATA_STORE
    payload: DataStorePayload  # type: ignore[assignment]


class TrustBoundaryPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    kind: Literal["network", "auth", "encryption", "data", "process"] = "network"
    summary: str | None = None
    upstream_service: str | None = None
    downstream_service: str | None = None


class TrustBoundaryAtom(BaseAtom):
    type: Literal[AtomType.TRUST_BOUNDARY] = AtomType.TRUST_BOUNDARY
    payload: TrustBoundaryPayload  # type: ignore[assignment]


class ArchitectureRulePayload(BaseModel):
    """An explicit architecture constraint or specification.

    Ingested from ADRs, design docs, README architecture sections, or
    manually defined by teams. Used by the assembler to detect deviations
    between intended and actual code structure.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    category: Literal[
        "structural",
        "dependency",
        "security",
        "communication",
        "data",
        "naming",
        "other",
    ] = "structural"
    description: str
    scope_path_glob: list[str] = []
    scope_services: list[str] = []
    source_doc: str | None = None
    source_url: str | None = None
    repo: str | None = None
    severity: Literal["info", "low", "medium", "high", "critical"] = "medium"


class ArchitectureRuleAtom(BaseAtom):
    type: Literal[AtomType.ARCHITECTURE_RULE] = AtomType.ARCHITECTURE_RULE
    payload: ArchitectureRulePayload  # type: ignore[assignment]


__all__ = [
    "ArchitectureRuleAtom",
    "ArchitectureRulePayload",
    "CodeAtom",
    "CodePayload",
    "DataStoreAtom",
    "DataStorePayload",
    "DependencyAtom",
    "DependencyPayload",
    "FunctionAtom",
    "FunctionPayload",
    "ImportAtom",
    "ImportPayload",
    "RepoAtom",
    "RepoPayload",
    "ServiceAtom",
    "ServicePayload",
    "TrustBoundaryAtom",
    "TrustBoundaryPayload",
]
