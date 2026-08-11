from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator

ECOSYSTEM = Literal["npm", "pypi"]
DEPENDENCY_GROUP = Literal["runtime", "dev", "optional", "transitive", "unknown"]
SEVERITY = Literal["critical", "high", "medium", "low", "info"]
REASON_CODE = Literal[
    "known_vulnerability",
    "malicious_package",
    "possible_typosquat",
    "package_not_in_registry",
    "yanked_or_withdrawn",
    "deprecated_for_security",
    "org_policy_blocked",
    "new_package",
    "low_adoption",
    "provenance_metadata_incomplete",
    "limited_maintainer_signal",
    "license_metadata_incomplete",
    "unpinned_unverified_latest",
    "unsupported_ecosystem",
    "parser_uncertain",
]
CONFIDENCE = Literal["high", "medium", "low"]
SOURCE = Literal["mcp", "pr"]
VERDICT = Literal["allow", "warn", "block"]
DATA_SOURCE = Literal[
    "osv",
    "npm_registry",
    "pypi_registry",
    "cache",
    "package_lock",
    "poetry_lock",
    "pipfile_lock",
    "requirements",
    "epss",
    "kev",
    "static_reachability",
]
REMEDIATION_KIND = Literal["version_upgrade", "alternative", "removal", "suppression", "config_change"]
SEMANTIC_REACHABILITY_LABEL = Literal["likely_reachable", "possibly_reachable", "uncertain"]

DEPENDENCY_RELATIONSHIP = Literal["direct", "transitive", "unknown"]
LOCKFILE_KIND = Literal["package-lock", "poetry-lock", "pipfile-lock", "requirements", "none"]
EXPLOITABILITY_LEVEL = Literal["known_exploited", "high_epss", "elevated_epss", "low_epss", "unknown"]
STATIC_REACHABILITY_LABEL = Literal[
    "likely_used",
    "possibly_used",
    "no_static_evidence",
    "analysis_unavailable",
]
STATIC_REACHABILITY_EVIDENCE_KIND = Literal[
    "import",
    "require",
    "from_import",
    "call",
    "attribute",
    "config_reference",
]

if TYPE_CHECKING:
    from ai_engine.sca_intelligence.envelope import LLMAugmentation


class DependencyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi", "unknown"]
    name: str = Field(..., min_length=1, max_length=255)
    requested_specifier: str | None = Field(default=None, max_length=255)
    resolved_version: str | None = Field(default=None, max_length=255)
    dependency_group: DEPENDENCY_GROUP = "unknown"
    source_file: str | None = Field(default=None, max_length=512)


class ProjectContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_full_name: str | None = Field(default=None, max_length=512)
    branch: str | None = Field(default=None, max_length=255)
    base_branch: str | None = Field(default=None, max_length=255)

    @field_validator("branch", "base_branch")
    @classmethod
    def _validate_branch(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return v
        from shared.validation_utils import is_valid_git_ref

        if not is_valid_git_ref(v):
            raise ValueError("invalid branch name")
        return v.strip()


class DependencyPathNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    version: str | None = Field(default=None, max_length=255)
    dependency_group: DEPENDENCY_GROUP = "unknown"


class DependencyPath(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[DependencyPathNode] = Field(default_factory=list, max_length=32)
    truncated: bool = False


class DependencyGraphMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_files: list[str] = Field(default_factory=list, max_length=32)
    lockfile_kind: LOCKFILE_KIND = "none"
    node_count: int = Field(default=0, ge=0)
    edge_count: int = Field(default=0, ge=0)
    truncated: bool = False
    parser_warnings: list[str] = Field(default_factory=list, max_length=64)


class EPSSSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cve_id: str = Field(..., max_length=32)
    score: float = Field(..., ge=0.0, le=1.0)
    percentile: float = Field(..., ge=0.0, le=1.0)
    date: str = Field(..., max_length=32)
    source: Literal["first_epss"] = "first_epss"


class KEVSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cve_id: str = Field(..., max_length=32)
    vendor_project: str | None = Field(default=None, max_length=255)
    product: str | None = Field(default=None, max_length=255)
    date_added: str | None = Field(default=None, max_length=32)
    due_date: str | None = Field(default=None, max_length=32)
    source: Literal["cisa_kev"] = "cisa_kev"


class ExploitabilitySignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: EXPLOITABILITY_LEVEL = "unknown"
    epss: list[EPSSSignal] = Field(default_factory=list, max_length=16)
    kev: list[KEVSignal] = Field(default_factory=list, max_length=16)
    explanation: str = Field(default="", max_length=512)


class StaticReachabilityEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: STATIC_REACHABILITY_EVIDENCE_KIND
    file: str = Field(..., max_length=512)
    line: int = Field(..., ge=1)
    symbol: str | None = Field(default=None, max_length=255)
    excerpt: str = Field(..., max_length=500)


class StaticReachabilityHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: STATIC_REACHABILITY_LABEL
    confidence: CONFIDENCE
    evidence: list[StaticReachabilityEvidence] = Field(default_factory=list, max_length=20)
    analysis_depth: Literal["manifest_only", "imports", "imports_and_calls"] = "manifest_only"
    explanation: str = Field(default="", max_length=512)


class AdvisoryRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., max_length=128)
    severity: SEVERITY
    fixed_versions: list[str] = Field(default_factory=list)
    url: str = Field(..., max_length=1024)
    aliases: list[str] = Field(default_factory=list, max_length=32)
    exploitability: ExploitabilitySignal | None = None


class SemanticReachabilityHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: SEMANTIC_REACHABILITY_LABEL
    confidence: CONFIDENCE
    augmentation: "LLMAugmentation"


class RemediationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: REMEDIATION_KIND
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    verification: "VerifyDependenciesResult"
    augmentation: "LLMAugmentation"


class PackageFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi", "unknown"]
    name: str = Field(..., max_length=255)
    requested_specifier: str | None = Field(default=None, max_length=255)
    resolved_version: str | None = Field(default=None, max_length=255)
    severity: SEVERITY
    reason_codes: list[REASON_CODE] = Field(..., min_length=1)
    confidence: CONFIDENCE = "medium"
    reason: str = Field(..., max_length=1024)
    advisories: list[AdvisoryRef] = Field(default_factory=list)
    source_file: str | None = Field(default=None, max_length=512)
    explanation: "LLMAugmentation | None" = None
    remediation_candidates: list[RemediationCandidate] = Field(default_factory=list)
    semantic_reachability: SemanticReachabilityHint | None = None
    relationship: DEPENDENCY_RELATIONSHIP = "unknown"
    dependency_paths: list[DependencyPath] = Field(default_factory=list, max_length=8)
    introduced_by: list[str] = Field(default_factory=list, max_length=16)
    graph_context: DependencyGraphMetadata | None = None
    exploitability: ExploitabilitySignal | None = None
    static_reachability: StaticReachabilityHint | None = None


class SaferVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    current_specifier: str | None = Field(default=None, max_length=255)
    recommended_specifier: str = Field(..., max_length=255)
    reason: str = Field(..., max_length=1024)


class SaferAlternative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    alternative: str = Field(..., max_length=255)
    recommended_specifier: str | None = Field(default=None, max_length=255)
    reason: str = Field(..., max_length=1024)


class ResultMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: str = Field(..., description="ISO-8601 UTC")
    engine_version: Literal["sca-v1", "sca-v2.5", "sca-v3.0"] = "sca-v1"
    data_sources: list[DATA_SOURCE] = Field(default_factory=list)
    cache_hit: bool = False
    engine_capabilities: list[str] = Field(default_factory=list)
    graph: DependencyGraphMetadata | None = None


class VerifyDependenciesResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: VERDICT
    summary: str = Field(..., max_length=2048)
    blocked_packages: list[PackageFinding] = Field(default_factory=list)
    risky_packages: list[PackageFinding] = Field(default_factory=list)
    safer_versions: list[SaferVersion] = Field(default_factory=list)
    safer_alternatives: list[SaferAlternative] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list, max_length=32)
    metadata: ResultMetadata

    _source_failures: list[dict[str, str]] = PrivateAttr(default_factory=list)


def _rebuild_with_augmentation() -> None:
    from ai_engine.sca_intelligence.envelope import LLMAugmentation

    namespace = {"LLMAugmentation": LLMAugmentation, "VerifyDependenciesResult": VerifyDependenciesResult}
    SemanticReachabilityHint.model_rebuild(_types_namespace=namespace)
    RemediationCandidate.model_rebuild(_types_namespace=namespace)
    PackageFinding.model_rebuild(_types_namespace=namespace)
