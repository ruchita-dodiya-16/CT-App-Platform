from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from services.mcp_security.errors import (
    MCP_SECURITY_DIFF_MAX_LINE_BYTES,
    MCP_SECURITY_DIFF_MAX_UTF8_BYTES,
)

UUID4_REGEX = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
WHERE_REGEX = r"^[A-Za-z0-9_./\\-]+:L\d+(?:-L\d+)?$"
# Graph findings anchor at an inclusive line range ``path:start-end`` rather
# than the single ``path:L<line>`` shape used for diff-based findings.
GRAPH_WHERE_REGEX = r"^[A-Za-z0-9_./\\-]*:\d+-\d+$"

SECURE_GRAPH_REVIEW_MAX_FILES = 64
SECURE_GRAPH_REVIEW_MAX_FILE_BYTES = 16 * 1024
SECURE_GRAPH_REVIEW_MAX_TOTAL_BYTES = 512 * 1024
SCA_INSTALL_COMMAND_MAX_BYTES = 8 * 1024
SCA_PACKAGES_MAX_MCP = 100
SCA_PACKAGES_MAX_PR = 200


class SecureIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str = Field(..., min_length=1)
    files_touched: list[str] = Field(default_factory=list, max_length=64)
    repo_signals: dict[str, str] = Field(default_factory=dict)

    @field_validator("task")
    @classmethod
    def _task_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 8 * 1024:
            raise ValueError("task exceeds 8KB")
        return value

    @field_validator("files_touched")
    @classmethod
    def _safe_repo_paths(cls, value: list[str]) -> list[str]:
        """Accept full repo-relative paths (plan §4.5 path-anchor fix).

        Earlier this validator rejected ``/`` entirely, which forced the
        IDE / MCP gateway to send basenames only and broke
        ``PolicyAtom.scope_path_glob`` / ``AdrAtom.linked_files_glob``
        matching on the Brain side. We now accept relative paths but
        still reject parent-traversal segments, absolute roots, and
        backslashes (which only appear in Windows paths or attacker
        payloads).
        """
        normalised: list[str] = []
        for entry in value:
            stripped = entry.strip()
            if not stripped or len(stripped) > 512:
                raise ValueError(f"invalid file path: {entry!r}")
            if "\\" in stripped:
                raise ValueError(f"invalid file path (backslash): {entry!r}")
            if stripped.startswith("/"):
                raise ValueError(f"invalid file path (must be repo-relative): {entry!r}")
            parts = stripped.split("/")
            if ".." in parts:
                raise ValueError(f"invalid file path (parent traversal): {entry!r}")
            normalised.append(stripped)
        return normalised


class BrainContextItemModel(BaseModel):
    """Single Brain atom rendered for an MCP tool response.

    The shape is intentionally permissive (``extra='ignore'``) because Brain
    enriches atoms with new fields over time — we surface what the agent needs
    today but tolerate forward-compatible additions without breaking the
    platform contract.
    """

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    summary: Optional[str] = None
    score: Optional[float] = None
    source_system: Optional[str] = None
    event_time: Optional[str] = None
    # Plan §4.5 — selected atom types (PatternAtom in particular) carry
    # payload fields like ``good_example`` that the critic prompt and the
    # suggested-pattern text fall back to. The payload stays optional so
    # older Brain responses that pre-date the typed buckets keep parsing.
    payload: Optional[dict] = None


class PriorAgentAttemptModel(BaseModel):
    """A single prior ``governance_trace`` entry surfaced for the next agent.

    Captures what another agent tried in this repo recently and what
    governance ruled — so the new agent doesn't repeat the same mistake.
    """

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    verdict: Optional[str] = None
    severity: Optional[str] = None
    summary: Optional[str] = None
    repo: Optional[str] = None
    agent_kind: Optional[str] = None
    days_ago: Optional[int] = None


class RiskSignalsModel(BaseModel):
    """Aggregate "how risky is the area I'm working in" snapshot.

    ``band`` is derived from the count tuple — see
    ``brain_assembler.strategies._ide_signals._risk_band``. Use it to
    pick a posture (high → require explicit security review, low → fast
    path) without having to interpret the raw counts in the agent.
    """

    model_config = ConfigDict(extra="ignore")

    scope: Literal["repo", "org"] = "org"
    repo: Optional[str] = None
    window_days: int = 30
    changes_30d: int = 0
    threats_30d: int = 0
    band: Literal["low", "medium", "high"] = "low"


class DepAdvisoryItemModel(BaseModel):
    """A single CVE/advisory atom linked to a dependency."""

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    summary: Optional[str] = None
    severity: Optional[str] = None


class DepAdvisoryModel(BaseModel):
    """Repo-scoped dependency entry with any CVE/KEV/EPSS links Brain has.

    The agent uses this to pre-emptively avoid vulnerable upgrades and
    to cite the linked CVE atom when proposing version bumps.
    """

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    package: str
    version: Optional[str] = None
    ecosystem: Optional[str] = None
    repo: Optional[str] = None
    known_cves_json: Optional[str] = None
    advisories: list[DepAdvisoryItemModel] = Field(default_factory=list)


class CodeOwnerModel(BaseModel):
    """``person``/``team`` atom — sparse today, lights up with CODEOWNERS ingest."""

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    name: str
    kind: Literal["person", "team"] = "person"


class RecentIncidentModel(BaseModel):
    """``incident``/``postmortem``/``outage`` atom relevant to this repo.

    Empty today (no postmortem ingestor) — schema is in place so the
    bucket lights up when ingestion lands.
    """

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    summary: str
    severity: Optional[str] = None
    days_ago: Optional[int] = None


class DeveloperGuidanceSignalModel(BaseModel):
    """Prioritised Brain signal meant for IDE-facing presentation.

    This is intentionally small and human-readable. Agents should use it to
    explain why Brain context matters without dumping every raw bucket.
    """

    model_config = ConfigDict(extra="ignore")

    kind: str
    summary: str
    why_it_matters: str
    atom_id: Optional[str] = None
    source_system: Optional[str] = None


class DeveloperGuidanceModel(BaseModel):
    """Enterprise IDE guidance distilled from the richer Brain buckets."""

    model_config = ConfigDict(extra="ignore")

    status: Literal["ready", "degraded", "unavailable"] = "unavailable"
    summary: str = "No Brain context was available for this request."
    top_signals: list[DeveloperGuidanceSignalModel] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    presentation: str = (
        "Mention only signals that changed the implementation, review, or install decision."
    )


class TestCoverageModel(BaseModel):
    """One ``TestAtom`` surfaced for the touched-file set.

    Comes from the host-side ``scripts/ingest_test_atoms.py`` AST scan;
    ``covers_json`` is the JSON-encoded list of imported-and-called
    function names so the consumer can render "test_X covers a, b, c"
    without a second round trip.
    """

    model_config = ConfigDict(extra="ignore")

    atom_id: Optional[str] = None
    test_name: str
    test_file: Optional[str] = None
    covers_json: Optional[str] = None
    line_start: int = 0
    repo: Optional[str] = None


class HotPathModel(BaseModel):
    """High-density source file in the repo (proxy for "team idioms").

    Derived from a combination of ``FunctionAtom`` count per file and
    recent ``ChangeAtom`` mentions. Used to anchor the agent into the
    repo's actual high-traffic files rather than its imagined ones.
    """

    model_config = ConfigDict(extra="ignore")

    file: str
    func_count: int = 0
    touches_90d: int = 0


class BrainContextSummaryModel(BaseModel):
    """Brain ``ide_guidance`` bundle summary attached to MCP security tool responses.

    Set ``available=False`` when Brain was disabled, timed out, or returned an
    unusable response — callers should treat that as advisory and continue.
    """

    model_config = ConfigDict(extra="ignore")

    available: bool = False
    degraded: bool = False
    items_count: int = 0
    # Core atom buckets — derived from ``bundle.items``.
    decisions: list[BrainContextItemModel] = Field(default_factory=list)
    threats: list[BrainContextItemModel] = Field(default_factory=list)
    policies: list[BrainContextItemModel] = Field(default_factory=list)
    related_changes: list[BrainContextItemModel] = Field(default_factory=list)
    related_files: list[BrainContextItemModel] = Field(default_factory=list)
    discussions: list[BrainContextItemModel] = Field(default_factory=list)
    # Auxiliary signals — derived from ``bundle.extras.signals`` (added
    # in the Sprint 1 / Sprint 2 "richer brain context" iterations).
    prior_agent_attempts: list[PriorAgentAttemptModel] = Field(default_factory=list)
    risk_signals: RiskSignalsModel = Field(default_factory=RiskSignalsModel)
    compliance_frameworks: list[str] = Field(default_factory=list)
    dep_advisories: list[DepAdvisoryModel] = Field(default_factory=list)
    code_owners: list[CodeOwnerModel] = Field(default_factory=list)
    recent_incidents: list[RecentIncidentModel] = Field(default_factory=list)
    # Sprint 3 additions: test linkage + hot-paths (team idioms proxy).
    test_coverage: list[TestCoverageModel] = Field(default_factory=list)
    hot_paths: list[HotPathModel] = Field(default_factory=list)
    # Plan §4.5 — Layer 5 IDE policy expansion buckets. Each maps to a
    # block on :class:`brain_core.bundle.BrainContextBundle`. Items here
    # were previously dropped on the floor by ``_classify_items``.
    adrs: list[BrainContextItemModel] = Field(default_factory=list)
    rfcs: list[BrainContextItemModel] = Field(default_factory=list)
    patterns: list[BrainContextItemModel] = Field(default_factory=list)
    antipatterns: list[BrainContextItemModel] = Field(default_factory=list)
    library_recommendations: list[BrainContextItemModel] = Field(default_factory=list)
    data_classifications: list[BrainContextItemModel] = Field(default_factory=list)
    commitments: list[BrainContextItemModel] = Field(default_factory=list)
    defensive_techniques: list[BrainContextItemModel] = Field(default_factory=list)
    policy_exceptions: list[BrainContextItemModel] = Field(default_factory=list)
    on_call: list[BrainContextItemModel] = Field(default_factory=list)
    live_activity: list[BrainContextItemModel] = Field(default_factory=list)
    # Typed BrainContextBundle envelope. The IDE / PR comment renderers
    # consume slices by name (e.g. ``typed_bundle.security.architecture_rules``)
    # so additions over time are transparent. Kept as ``dict`` because
    # the canonical pydantic model lives in ``brain_core.bundle`` and we
    # don't want to introduce a cross-package import here.
    typed_bundle: Optional[dict] = None
    developer_guidance: DeveloperGuidanceModel = Field(default_factory=DeveloperGuidanceModel)
    # Meta
    repo: Optional[str] = None
    latency_ms: int = 0
    source: str = "brain.ide_guidance"


class SecureIntentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context_id: str = Field(..., pattern=UUID4_REGEX)
    brief_text: str
    expires_at: str
    brain_context: Optional[BrainContextSummaryModel] = None


class SecurePlanCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: str = Field(..., min_length=1)
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)

    @field_validator("plan")
    @classmethod
    def _plan_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 16 * 1024:
            raise ValueError("plan exceeds 16KB")
        return value


class SecurePlanCheckResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["complete", "incomplete", "insecure"]
    missing_controls: list[str]
    insecure_controls: list[str]
    security_findings: list[str]
    evidence: dict[str, str]
    suggested_pattern_text: str
    confidence: Literal["high", "low"]
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)
    brain_context: Optional[BrainContextSummaryModel] = None

    @model_validator(mode="after")
    def _status_consistent(self) -> "SecurePlanCheckResponse":
        overlap = set(self.missing_controls).intersection(self.insecure_controls)
        if overlap:
            raise ValueError("missing_controls and insecure_controls must not overlap")
        if self.status == "complete" and (self.missing_controls or self.insecure_controls):
            raise ValueError("status=complete requires empty missing_controls and insecure_controls")
        if self.status == "incomplete" and not self.missing_controls:
            raise ValueError("status=incomplete requires non-empty missing_controls")
        if self.insecure_controls and self.status != "insecure":
            raise ValueError("insecure_controls require status=insecure")
        if self.status == "insecure" and not self.insecure_controls:
            raise ValueError("status=insecure requires non-empty insecure_controls")
        return self


class PerilModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    P: int = Field(..., ge=0, le=3)
    E: int = Field(..., ge=0, le=3)
    R: int = Field(..., ge=0, le=3)
    I: int = Field(..., ge=0, le=3)  # noqa: E741
    L: int = Field(..., ge=0, le=3)
    total: int = Field(..., ge=0, le=15)

    @model_validator(mode="after")
    def _total_consistent(self) -> "PerilModel":
        if self.total != (self.P + self.E + self.R + self.I + self.L):
            raise ValueError("peril.total must equal P+E+R+I+L")
        return self


class FindingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(..., min_length=1, max_length=64)
    where: str = Field(..., pattern=WHERE_REGEX)
    peril: PerilModel
    ask: str
    triage_leaf: Literal["tp", "fp1", "fp2", "fp3", "ar1", "ar2"]
    rationale_short: str
    evidence_lines: list[int]
    # Plan §5 — surfaces ``bundle.security.threat.suggested_remediation``
    # inline with the finding so the IDE agent applies the
    # organisation's blessed fix instead of inventing one. Optional so
    # legacy / Brain-disabled responses still validate.
    suggested_remediation: Optional[str] = Field(default=None, max_length=2048)


class SecureDiffReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diff: str = Field(..., min_length=1)
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)

    @field_validator("diff")
    @classmethod
    def _diff_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MCP_SECURITY_DIFF_MAX_UTF8_BYTES:
            raise ValueError("diff exceeds maximum allowed size")
        # Reject a pathological single huge line before it reaches the model /
        # proxy and times out as a 502.
        for line in value.split("\n"):
            if len(line.encode("utf-8")) > MCP_SECURITY_DIFF_MAX_LINE_BYTES:
                raise ValueError("diff contains a line exceeding the maximum allowed length")
        return value


class SecureDiffReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["block", "warn", "ok"]
    reason: str = ""
    findings: list[FindingModel]
    suggested_revision: str = ""
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)
    brain_context: Optional[BrainContextSummaryModel] = None


class SecureGraphReviewFile(BaseModel):
    """One inline file entry shipped from the MCP gateway to the backend."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, max_length=512)
    content: str = Field(default="")

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if normalized.startswith("/"):
            raise ValueError("path must be repo-relative, not absolute")
        if ".." in normalized.split("/"):
            raise ValueError("path may not contain parent traversal segments")
        if not normalized:
            raise ValueError("path must not be empty after normalization")
        if len(normalized) > 512:
            raise ValueError("path too long")
        return normalized

    @field_validator("content")
    @classmethod
    def _content_size(cls, value: str) -> str:
        if len(value.encode("utf-8", errors="replace")) > SECURE_GRAPH_REVIEW_MAX_FILE_BYTES:
            raise ValueError(
                f"content exceeds {SECURE_GRAPH_REVIEW_MAX_FILE_BYTES} bytes",
            )
        return value


class SecureGraphReviewRequest(BaseModel):
    """Request body for the ``secure_graph_review`` tool."""

    model_config = ConfigDict(extra="forbid")

    files: list[SecureGraphReviewFile] = Field(..., min_length=1)
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)

    @field_validator("files")
    @classmethod
    def _file_count(cls, value: list[SecureGraphReviewFile]) -> list[SecureGraphReviewFile]:
        if len(value) > SECURE_GRAPH_REVIEW_MAX_FILES:
            raise ValueError(
                f"too many files (max {SECURE_GRAPH_REVIEW_MAX_FILES})",
            )
        return value

    @model_validator(mode="after")
    def _total_bytes(self) -> "SecureGraphReviewRequest":
        total = sum(len(entry.content.encode("utf-8", errors="replace")) for entry in self.files)
        if total > SECURE_GRAPH_REVIEW_MAX_TOTAL_BYTES:
            raise ValueError(
                f"total content exceeds {SECURE_GRAPH_REVIEW_MAX_TOTAL_BYTES} bytes",
            )
        return self


class GraphFindingModel(BaseModel):
    """Graph-review-specific finding shape.

    Differs from :class:`FindingModel` in that it carries the LLM verifier
    verdict, a human-readable source → sink trace, and the missing-control
    the detector rule flagged.
    """

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=1, max_length=64)
    category: str = Field(..., min_length=1, max_length=64)
    severity: Literal["high", "medium", "low"]
    where: str = Field(..., pattern=GRAPH_WHERE_REGEX)
    peril: PerilModel
    ask: str
    triage_leaf: Literal["tp", "fp1", "fp2", "fp3", "ar1", "ar2"]
    rationale_short: str
    trace: str
    missing_control: str = Field(default="", max_length=128)
    verdict: Literal["true_positive", "false_positive", "uncertain"]
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str
    suggested_fix: str
    evidence_nodes: list[str]
    llm_used: bool
    llm_error: Optional[str] = None


class SecureGraphReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["block", "warn", "ok"]
    reason: str = ""
    findings: list[GraphFindingModel]
    suggested_revision: str = ""
    context_id: Optional[str] = Field(default=None, pattern=UUID4_REGEX)
    stats: dict[str, int]
    # Plan §5 — secure_graph_review now fetches Brain context so the
    # agent sees the same org-specific signal as secure_intent /
    # secure_plan_check / secure_diff_review.
    brain_context: Optional[BrainContextSummaryModel] = None


class RecordDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accepted_risk", "false_positive", "must_fix_later"]
    category: str = Field(..., min_length=1, max_length=64)
    where: str = Field(..., pattern=f"(?:{WHERE_REGEX})|(?:{GRAPH_WHERE_REGEX})")
    justification: str = Field(..., min_length=1)
    peril: PerilModel

    @field_validator("justification")
    @classmethod
    def _justification_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 4 * 1024:
            raise ValueError("justification exceeds 4KB")
        return value


class RecordDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(..., pattern=UUID4_REGEX)
    stored_at: str


class DependencyRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi", "unknown"]
    name: str = Field(..., min_length=1, max_length=255)
    requested_specifier: Optional[str] = Field(default=None, max_length=255)
    resolved_version: Optional[str] = Field(default=None, max_length=255)
    dependency_group: Literal["runtime", "dev", "optional", "transitive", "unknown"] = "unknown"
    source_file: Optional[str] = Field(default=None, max_length=512)


class ProjectContextModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_full_name: Optional[str] = Field(default=None, max_length=512)
    branch: Optional[str] = Field(default=None, max_length=255)
    base_branch: Optional[str] = Field(default=None, max_length=255)

    @field_validator("branch", "base_branch")
    @classmethod
    def _validate_branch(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return v
        from shared.validation_utils import is_valid_git_ref

        if not is_valid_git_ref(v):
            raise ValueError("invalid branch name")
        return v.strip()


class VerifyDependenciesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["mcp", "pr"]
    install_command: Optional[str] = Field(default=None)
    package_manager: Literal["npm", "pip", "poetry", "uv", "unknown"]
    packages: list[DependencyRequestModel] = Field(..., min_length=1)
    project_context: Optional[ProjectContextModel] = None

    @field_validator("install_command")
    @classmethod
    def _install_command_size(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if len(v.encode("utf-8")) > SCA_INSTALL_COMMAND_MAX_BYTES:
            raise ValueError("install_command exceeds 8KB")
        return v

    @model_validator(mode="after")
    def _enforce_source_rules(self) -> "VerifyDependenciesRequest":
        if self.source == "mcp" and not self.install_command:
            raise ValueError("install_command is required for source='mcp'")
        cap = SCA_PACKAGES_MAX_MCP if self.source == "mcp" else SCA_PACKAGES_MAX_PR
        if len(self.packages) > cap:
            raise ValueError(f"packages exceeds cap for source={self.source} ({cap})")
        return self


class EPSSSignalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cve_id: str = Field(..., max_length=32)
    score: float = Field(..., ge=0.0, le=1.0)
    percentile: float = Field(..., ge=0.0, le=1.0)
    date: str = Field(..., max_length=32)
    source: Literal["first_epss"] = "first_epss"


class KEVSignalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cve_id: str = Field(..., max_length=32)
    vendor_project: Optional[str] = Field(default=None, max_length=255)
    product: Optional[str] = Field(default=None, max_length=255)
    date_added: Optional[str] = Field(default=None, max_length=32)
    due_date: Optional[str] = Field(default=None, max_length=32)
    source: Literal["cisa_kev"] = "cisa_kev"


class ExploitabilitySignalModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Literal["known_exploited", "high_epss", "elevated_epss", "low_epss", "unknown"] = "unknown"
    epss: list[EPSSSignalModel] = Field(default_factory=list, max_length=16)
    kev: list[KEVSignalModel] = Field(default_factory=list, max_length=16)
    explanation: str = Field(default="", max_length=512)


class DependencyPathNodeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    version: Optional[str] = Field(default=None, max_length=255)
    dependency_group: Literal["runtime", "dev", "optional", "transitive", "unknown"] = "unknown"


class DependencyPathModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[DependencyPathNodeModel] = Field(default_factory=list, max_length=32)
    truncated: bool = False


class DependencyGraphMetadataModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_files: list[str] = Field(default_factory=list, max_length=32)
    lockfile_kind: Literal["package-lock", "poetry-lock", "pipfile-lock", "requirements", "none"] = "none"
    node_count: int = Field(default=0, ge=0)
    edge_count: int = Field(default=0, ge=0)
    truncated: bool = False
    parser_warnings: list[str] = Field(default_factory=list, max_length=64)


class StaticReachabilityEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["import", "require", "from_import", "call", "attribute", "config_reference"]
    file: str = Field(..., max_length=512)
    line: int = Field(..., ge=1)
    symbol: Optional[str] = Field(default=None, max_length=255)
    excerpt: str = Field(..., max_length=500)


class StaticReachabilityHintModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Literal["likely_used", "possibly_used", "no_static_evidence", "analysis_unavailable"]
    confidence: Literal["high", "medium", "low"]
    evidence: list[StaticReachabilityEvidenceModel] = Field(default_factory=list, max_length=20)
    analysis_depth: Literal["manifest_only", "imports", "imports_and_calls"] = "manifest_only"
    explanation: str = Field(default="", max_length=512)


class AdvisoryRefModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., max_length=128)
    severity: Literal["critical", "high", "medium", "low", "info"]
    fixed_versions: list[str] = Field(default_factory=list)
    url: str = Field(..., max_length=1024)
    aliases: list[str] = Field(default_factory=list, max_length=32)
    exploitability: Optional[ExploitabilitySignalModel] = None


class PackageFindingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi", "unknown"]
    name: str = Field(..., max_length=255)
    requested_specifier: Optional[str] = Field(default=None, max_length=255)
    resolved_version: Optional[str] = Field(default=None, max_length=255)
    severity: Literal["critical", "high", "medium", "low", "info"]
    reason_codes: list[str] = Field(..., min_length=1)
    confidence: Literal["high", "medium", "low"] = "medium"
    reason: str = Field(..., max_length=1024)
    advisories: list[AdvisoryRefModel] = Field(default_factory=list)
    source_file: Optional[str] = Field(default=None, max_length=512)
    explanation: Optional[dict] = None
    remediation_candidates: list[dict] = Field(default_factory=list)
    semantic_reachability: Optional[dict] = None
    relationship: Literal["direct", "transitive", "unknown"] = "unknown"
    dependency_paths: list[DependencyPathModel] = Field(default_factory=list, max_length=8)
    introduced_by: list[str] = Field(default_factory=list, max_length=16)
    graph_context: Optional[DependencyGraphMetadataModel] = None
    exploitability: Optional[ExploitabilitySignalModel] = None
    static_reachability: Optional[StaticReachabilityHintModel] = None


class SaferVersionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    current_specifier: Optional[str] = Field(default=None, max_length=255)
    recommended_specifier: str = Field(..., max_length=255)
    reason: str = Field(..., max_length=1024)


class SaferAlternativeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ecosystem: Literal["npm", "pypi"]
    name: str = Field(..., max_length=255)
    alternative: str = Field(..., max_length=255)
    recommended_specifier: Optional[str] = Field(default=None, max_length=255)
    reason: str = Field(..., max_length=1024)


class ResultMetadataModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: str
    engine_version: Literal["sca-v1", "sca-v2.5", "sca-v3.0"] = "sca-v1"
    data_sources: list[
        Literal[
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
    ] = Field(default_factory=list)
    cache_hit: bool = False
    engine_capabilities: list[str] = Field(default_factory=list)
    graph: Optional[DependencyGraphMetadataModel] = None


class VerifyDependenciesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["allow", "warn", "block"]
    summary: str = Field(..., max_length=2048)
    blocked_packages: list[PackageFindingModel] = Field(default_factory=list)
    risky_packages: list[PackageFindingModel] = Field(default_factory=list)
    safer_versions: list[SaferVersionModel] = Field(default_factory=list)
    safer_alternatives: list[SaferAlternativeModel] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list, max_length=32)
    metadata: ResultMetadataModel
    # Plan §5 — Brain-fed context per package (KEV / EPSS / License /
    # SBOM / prior org Decision lookups). Empty when Brain is disabled.
    brain_context: Optional[BrainContextSummaryModel] = None
