"""
Pydantic schemas for the Contextual Intelligence governance API.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

# ── Enums ───────────────────────────────────────────────────────────


class PolicyMode(str, Enum):
    MONITOR = "monitor"
    ENFORCE = "enforce"


class HookVerdict(str, Enum):
    ALLOW = "allow"
    BLOCK = "block"
    WARN = "warn"


class HandshakeStatus(str, Enum):
    ACTIVE = "active"
    BYPASS = "bypass"


# ── Handshake ───────────────────────────────────────────────────────


class HandshakeRequest(BaseModel):
    agent_name: Optional[str] = Field(None, max_length=100)
    ide_source: Optional[str] = Field(None, max_length=50)
    client_version: Optional[str] = Field(None, max_length=50)


class HandshakeResponse(BaseModel):
    status: HandshakeStatus
    org_id: int
    mode: PolicyMode
    fail_open: bool
    message: str = "OK"


# ── Policy Analysis ────────────────────────────────────────────────


class AnalyzePayload(BaseModel):
    event_type: str = Field(..., max_length=100)
    hook_event_name: Optional[str] = Field(None, max_length=100)
    command: Optional[str] = Field(None, max_length=5000)
    prompt: Optional[str] = Field(None, max_length=50000)
    file_path: Optional[str] = Field(None, max_length=1000)
    code_snippet: Optional[str] = Field(None, max_length=50000)
    tool_name: Optional[str] = Field(None, max_length=200)
    tool_input: Optional[str] = Field(None, max_length=50000)
    agent_name: Optional[str] = Field(None, max_length=100)
    ide_source: Optional[str] = Field(None, max_length=50)
    conversation_id: Optional[str] = Field(None, max_length=255)
    # Git / repo context
    repo_name: Optional[str] = Field(None, max_length=500)
    branch_name: Optional[str] = Field(None, max_length=255)
    commit_sha: Optional[str] = Field(None, max_length=40)
    working_directory: Optional[str] = Field(None, max_length=1000)
    user_email: Optional[str] = Field(None, max_length=255)
    metadata: Optional[dict[str, Any]] = None
    # ── AI Engineering Metrics fields (Phase 1) ───────────────────────
    model_id: Optional[str] = Field(None, max_length=250)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    generation_outcome: Optional[str] = Field(None, max_length=20)
    prompt_hash: Optional[str] = Field(None, max_length=64)
    hook_latency_ms: Optional[int] = None
    workspace_path: Optional[str] = Field(None, max_length=500)
    # ── Phase 1 Enhancement fields ──────────────────────────────────
    generation_id: Optional[str] = Field(None, max_length=255)
    cursor_version: Optional[str] = Field(None, max_length=50)
    composer_mode: Optional[str] = Field(None, max_length=20)
    is_background_agent: Optional[bool] = None
    transcript_path: Optional[str] = Field(None, max_length=500)
    attachments: Optional[list[dict[str, Any]]] = None
    tool_duration_ms: Optional[int] = None
    tool_output_summary: Optional[str] = Field(None, max_length=200)
    stop_status: Optional[str] = Field(None, max_length=20)
    loop_count: Optional[int] = None
    context_usage_percent: Optional[float] = None
    context_tokens: Optional[int] = None
    context_window_size: Optional[int] = None
    session_reason: Optional[str] = Field(None, max_length=50)
    session_duration_ms: Optional[int] = None
    subagent_type: Optional[str] = Field(None, max_length=50)
    modified_files: Optional[list[str]] = None
    # ── Agent Decision Trail fields (Layer 1) ────────────────────────────────
    exit_code: Optional[int] = None


class PolicyViolation(BaseModel):
    policy_id: int
    policy_name: str
    rule: str
    severity: str
    message: str


class AgentIntelligence(BaseModel):
    """LLM-powered intelligence attached to the analyze response.

    This is the PRIMARY intelligence source for hook decisions.
    The regex-based ``PolicyEngine`` provides a safety net for
    admin-configured hard rules; this field carries the real
    reasoning from AI agents.

    Populated for eligible hook events:
    - ``beforeSubmitPrompt`` / ``UserPromptSubmit``: guidance fields
    - ``afterFileEdit`` / ``PostToolUse``: validation fields
    """

    # Pre-generation (guidance)
    intent: Optional[str] = None
    guidance: list[str] = []
    relevant_rules: list[dict[str, Any]] = []
    rule_count: int = 0
    has_guidance: bool = False

    # Post-generation (validation)
    follows_rules: Optional[bool] = None
    violations: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    has_violations: bool = False
    files_analyzed: list[str] = []

    agent_errors: list[str] = []
    elapsed_ms: int = 0


class AnalyzeResponse(BaseModel):
    verdict: HookVerdict
    violations: list[PolicyViolation] = []
    trace_id: str
    message: str = ""
    intelligence: Optional[AgentIntelligence] = None


# ── Policy CRUD ─────────────────────────────────────────────────────


class PolicyRuleSchema(BaseModel):
    pattern: str = Field(
        ...,
        description="Regex or keyword pattern",
    )
    target: str = Field(
        "command",
        description="Field to match: command | file_path | code_snippet",
    )
    severity: str = Field(
        "medium",
        description="low | medium | high | critical",
    )
    message: str = Field(
        "",
        description="Human-readable explanation",
    )


class PolicyCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: Optional[str] = None
    mode: PolicyMode = PolicyMode.MONITOR
    rules: list[PolicyRuleSchema] = []
    is_active: bool = True
    priority: int = 0


class PolicyUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = None
    mode: Optional[PolicyMode] = None
    rules: Optional[list[PolicyRuleSchema]] = None
    is_active: Optional[bool] = None
    priority: Optional[int] = None


class PolicyResponse(BaseModel):
    id: int
    org_id: int
    name: str
    description: Optional[str]
    mode: PolicyMode
    rules: list[dict[str, Any]]
    is_active: bool
    priority: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Governance Config ───────────────────────────────────────────────


class GovernanceConfigUpdate(BaseModel):
    fail_open: Optional[bool] = None
    default_mode: Optional[PolicyMode] = None
    ide_overrides: Optional[dict[str, Any]] = None
    blocked_commands: Optional[list[str]] = None
    allowed_domains: Optional[list[str]] = None
    # Advisory verification controls (additive — defaults preserve current
    # behaviour: blocking off, threshold 50).
    verification_blocking_enabled: Optional[bool] = None
    verification_block_threshold: Optional[int] = Field(default=None, ge=0, le=100)


class GovernanceConfigResponse(BaseModel):
    id: int
    org_id: int
    fail_open: bool
    default_mode: PolicyMode
    ide_overrides: Optional[dict[str, Any]]
    blocked_commands: Optional[list[str]]
    allowed_domains: Optional[list[str]]
    verification_blocking_enabled: bool = False
    verification_block_threshold: int = 50
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Advisory verification ────────────────────────────────────────────


class VerificationAdvisoryResponse(BaseModel):
    id: int
    org_id: int
    change_id: str
    pr_run_id: Optional[int] = None
    agent_id: Optional[str] = None
    score: Optional[int] = None
    verdict: str
    reasons: Optional[dict[str, Any]] = None
    posted_status: Optional[str] = None
    chain_hash: Optional[str] = None
    blocking_enabled_at_post: bool = False
    block_threshold_at_post: int = 50
    created_at: datetime
    overridden: bool = False
    override_reason: Optional[str] = None
    override_actor_user_id: Optional[int] = None

    model_config = {"from_attributes": True}


class VerificationOverrideRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=2000)


class VerificationOverrideResponse(BaseModel):
    id: int
    advisory_id: int
    org_id: int
    actor_user_id: Optional[int] = None
    reason: str
    chain_hash: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Agent Trace ─────────────────────────────────────────────────────


class AgentTraceResponse(BaseModel):
    id: int
    org_id: int
    user_id: Optional[int]
    policy_id: Optional[int]
    event_type: str
    agent_name: Optional[str]
    ide_source: Optional[str]
    repo_name: Optional[str]
    branch_name: Optional[str]
    commit_sha: Optional[str]
    working_directory: Optional[str]
    user_email: Optional[str]
    verdict: HookVerdict
    reason: Optional[str]
    token_usage: Optional[int]
    latency_ms: Optional[int]
    created_at: datetime
    # ── AI Engineering Metrics fields (Phase 1) ──────────────────────────────
    conversation_id: Optional[str] = None
    workspace_path: Optional[str] = None
    model_id: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    estimated_cost_usd: Optional[float] = None
    generation_outcome: Optional[str] = None
    prompt_hash: Optional[str] = None
    hook_latency_ms: Optional[int] = None
    feature_tag: Optional[str] = None
    retry_of_trace_id: Optional[int] = None
    # ── Phase 1 Enhancement fields ────────────────────────────────────────────
    generation_id: Optional[str] = None
    composer_mode: Optional[str] = None
    is_background_agent: Optional[bool] = None
    cursor_version: Optional[str] = None
    # Prompt intelligence (deterministic + async LLM enrichment)
    prompt_intent: Optional[str] = None
    prompt_complexity: Optional[str] = None
    intent_confidence: Optional[float] = None
    # Tool execution telemetry
    tool_duration_ms: Optional[int] = None
    tool_output_summary: Optional[str] = None
    # Agent loop / stop signals
    stop_status: Optional[str] = None
    loop_count: Optional[int] = None
    # Context window pressure
    context_usage_pct: Optional[float] = None
    context_tokens: Optional[int] = None
    context_window_size: Optional[int] = None
    # Attachment and file-edit counts
    attachments_count: Optional[int] = None
    modified_files_count: Optional[int] = None
    # Subagent identity
    subagent_type: Optional[str] = None
    # ── Agent Decision Trail (Layer 1) ────────────────────────────────────────
    prompt_text: Optional[str] = None
    code_snippet: Optional[str] = None
    exit_code: Optional[int] = None
    thought_summary: Optional[str] = None
    pr_phase: Optional[str] = None

    model_config = {"from_attributes": True}


class AgentTraceListResponse(BaseModel):
    traces: list[AgentTraceResponse]
    total: int
    page: int
    page_size: int


# ── Telemetry / COGS ──────────────────────────────


class COGSReport(BaseModel):
    org_id: int
    period_start: datetime
    period_end: datetime
    total_traces: int
    total_tokens: int
    estimated_cost_usd: float
    by_agent: dict[str, dict[str, Any]] = {}
    by_verdict: dict[str, int] = {}


# ── Analytics breakdowns ──────────────────────────


class DimensionCount(BaseModel):
    name: str
    traces: int
    tokens: int
    cost_usd: float
    blocks: int
    warns: int


class TimelineBucket(BaseModel):
    period: str
    traces: int
    tokens: int
    blocks: int
    warns: int


class AuditAnalyticsResponse(BaseModel):
    org_id: int
    period_start: datetime
    period_end: datetime
    by_verdict: dict[str, int] = {}
    by_verdict_key_events: dict[str, int] = {}
    by_user: list[DimensionCount] = []
    by_repo: list[DimensionCount] = []
    by_branch: list[DimensionCount] = []
    by_ide: list[DimensionCount] = []
    timeline: list[TimelineBucket] = []


# ── Phase 2D: Release-readiness gate (plan §4.2 #2) ────────────────


class ReadinessGateStatus(str, Enum):
    """Per-gate evaluation outcome."""

    PASS = "pass"
    WARN = "warn"
    BLOCK = "block"
    UNKNOWN = "unknown"


class ReadinessGateReason(BaseModel):
    """Structured reason for a gate verdict.

    ``code`` is a stable string the UI can switch on (e.g.
    ``"slo_budget_exhausted"``); ``message`` is human-readable. Optional
    citation list points at the underlying atoms so the reason is
    auditable.
    """

    code: str
    message: str
    severity: str = "info"
    citations: list[str] = Field(default_factory=list)


class ReadinessGate(BaseModel):
    """One of the 7 NEW gates from plan §4.2 #2.

    Schema is intentionally compact so the page can render any gate
    uniformly (badge + tooltip + drill-down).
    """

    name: str
    status: ReadinessGateStatus = ReadinessGateStatus.UNKNOWN
    summary: str | None = None
    reasons: list[ReadinessGateReason] = Field(default_factory=list)
    evaluated_at: datetime | None = None


class ReadinessComponent(BaseModel):
    """A weighted component of the legacy readiness score (plan §4.2 #2).

    Mirrors ``ChangeAtom.readiness_components``: plan_checks (40%),
    risk (25%), human_review (20%), precedent (15%).
    """

    name: str
    weight: float
    score: float | None = None
    band: str | None = None
    description: str | None = None


class ReadinessGateResponse(BaseModel):
    """Consolidated gate verdict for ``GET /v1/changes/{id}/readiness-gate``."""

    change_id: str
    org_id: int
    status: ReadinessGateStatus
    score: float | None = None
    band: str | None = None
    components: list[ReadinessComponent] = Field(default_factory=list)
    gates: list[ReadinessGate] = Field(default_factory=list)
    failing_gates: list[str] = Field(default_factory=list)
    warning_gates: list[str] = Field(default_factory=list)
    generated_at: datetime | None = None
    enabled: bool = True
    message: str | None = None
