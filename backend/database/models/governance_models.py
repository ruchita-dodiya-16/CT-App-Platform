"""
Governance database models - Policy, AgentTrace, GovernanceConfig.

Supports the Contextual Intelligence governance layer for AI agent
monitoring, policy enforcement, and audit trail persistence.
"""

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base


class PolicyMode(str, enum.Enum):
    MONITOR = "monitor"
    ENFORCE = "enforce"


class HookVerdict(str, enum.Enum):
    ALLOW = "allow"
    BLOCK = "block"
    WARN = "warn"


class GovernancePolicy(Base):
    """
    Organisation-scoped governance policy.

    Each policy defines a set of rules (JSON) that the analysis
    engine evaluates against incoming agent payloads.
    """

    __tablename__ = "governance_policies"
    __table_args__ = (Index("idx_gov_policy_org_active", "org_id", "is_active"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=PolicyMode.MONITOR.value,
    )

    rules: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        server_default="[]",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    traces = relationship(
        "AgentTrace",
        back_populates="policy",
        lazy="selectin",
    )


class AgentTrace(Base):
    """
    Immutable audit log of every governance decision.

    Records the verdict (allow / block / warn) produced by the
    policy engine for each agent action passing through the hook.
    Extended with AI engineering metrics columns (Phase 1).
    """

    __tablename__ = "agent_traces"
    __table_args__ = (
        Index("idx_trace_org_created", "org_id", "created_at"),
        Index("idx_trace_org_verdict", "org_id", "verdict"),
        Index("idx_trace_org_event", "org_id", "event_type"),
        Index("idx_trace_model_id", "model_id"),
        Index("idx_trace_prompt_hash", "prompt_hash"),
        Index("idx_trace_feature_tag", "feature_tag"),
        Index("idx_trace_conversation_id", "conversation_id"),
        Index("idx_trace_generation_id", "generation_id"),
        Index("idx_trace_pr_phase", "pr_phase"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    policy_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey(
            "governance_policies.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    agent_name: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    ide_source: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )

    # Git / repo context for audit analytics
    repo_name: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        index=True,
    )
    branch_name: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    commit_sha: Mapped[Optional[str]] = mapped_column(
        String(40),
        nullable=True,
    )
    working_directory: Mapped[Optional[str]] = mapped_column(
        String(1000),
        nullable=True,
    )
    user_email: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )

    payload_hash: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    payload_summary: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )

    verdict: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=HookVerdict.ALLOW.value,
    )
    reason: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    token_usage: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    latency_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )

    # ── AI Engineering Metrics columns (Phase 1) ──────────────────────
    # Session / identity correlation
    conversation_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    workspace_path: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )

    # Model identity and token economics
    model_id: Mapped[Optional[str]] = mapped_column(
        String(250),
        nullable=True,
    )
    input_tokens: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    output_tokens: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    estimated_cost_usd: Mapped[Optional[float]] = mapped_column(
        Numeric(12, 6),
        nullable=True,
    )

    # Generation quality signals
    generation_outcome: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )
    prompt_hash: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    retry_of_trace_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("agent_traces.id", ondelete="SET NULL"),
        nullable=True,
    )
    hook_latency_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Feature / initiative attribution
    feature_tag: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    # ── AI Engineering Metrics columns (Phase 1 Enhancement) ───────────
    # Generation-level identity
    generation_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    composer_mode: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )
    is_background_agent: Mapped[Optional[bool]] = mapped_column(
        Boolean,
        nullable=True,
    )
    transcript_path: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    cursor_version: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )

    # Prompt intelligence (populated by prompt_classifier)
    prompt_intent: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    prompt_complexity: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )
    intent_confidence: Mapped[Optional[float]] = mapped_column(
        Numeric(3, 2),
        nullable=True,
    )

    # Tool execution metrics
    tool_duration_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    tool_output_summary: Mapped[Optional[str]] = mapped_column(
        String(200),
        nullable=True,
    )

    # Agent loop / stop metrics
    stop_status: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )
    loop_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Context window pressure
    context_usage_pct: Mapped[Optional[float]] = mapped_column(
        Numeric(5, 2),
        nullable=True,
    )
    context_tokens: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    context_window_size: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    attachments_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Subagent identity — set on subagentStart / subagentStop / SubagentStop events
    subagent_type: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )

    # Count of files the agent modified during this turn (from modified_files array)
    # Populated on afterFileEdit (always 1) and subagentStop (len of list)
    modified_files_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # ── Agent Decision Trail columns (Layer 1) ────────────────────────────────
    # Raw prompt text (truncated to 4000 chars) — beforeSubmitPrompt / UserPromptSubmit
    prompt_text: Mapped[Optional[str]] = mapped_column(
        String(4000),
        nullable=True,
    )

    # Edited code content or tool output content (truncated to 8000 chars)
    # afterFileEdit, PostToolUse, PostToolUseFailure
    code_snippet: Mapped[Optional[str]] = mapped_column(
        String(8000),
        nullable=True,
    )

    # Shell/tool exit code — afterShellExecution (Cursor), PostToolUse (Claude)
    exit_code: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Agent reasoning text (truncated to 500 chars) — afterAgentThought
    thought_summary: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )

    # Pre-PR vs Post-PR label — back-filled by link_traces_to_pr Celery task
    # Values: "pre_pr" | "post_pr" | None (not yet resolved)
    pr_phase: Mapped[Optional[str]] = mapped_column(
        String(10),
        nullable=True,
    )

    policy = relationship(
        "GovernancePolicy",
        back_populates="traces",
        lazy="selectin",
    )


class VerificationAdvisoryVerdict(str, enum.Enum):
    APPROVED = "approved"
    BLOCKED = "blocked"
    NEEDS_REVIEW = "needs_review"
    UNKNOWN = "unknown"


class VerificationAdvisory(Base):
    """
    One row per Brain advisory verify_agent_action call.

    Records the score, verdict, reasons, the GitHub status state posted,
    and a snapshot of the GovernanceConfig blocking flags at posting time
    so the override audit trail can answer "was blocking enabled when this fired?".
    """

    __tablename__ = "verification_advisories"
    __table_args__ = (
        Index("idx_verify_advisory_org_created", "org_id", "created_at"),
        Index("idx_verify_advisory_change", "change_id"),
        Index("idx_verify_advisory_pr_run", "pr_run_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    change_id: Mapped[str] = mapped_column(String(255), nullable=False)
    pr_run_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("pr_analysis_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    agent_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    verdict: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="unknown",
    )
    reasons: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    posted_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    chain_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    blocking_enabled_at_post: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    block_threshold_at_post: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="50"
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )

    overrides = relationship(
        "VerificationOverride",
        back_populates="advisory",
        lazy="selectin",
        cascade="all, delete-orphan",
    )


class VerificationOverride(Base):
    """
    Admin override audit trail for a VerificationAdvisory.

    References verification_advisories.id with ON DELETE CASCADE.
    Stores the actor, free-form reason, and the Brain chain_hash returned
    by fork_emit_governance_verdict(override=True).
    """

    __tablename__ = "verification_overrides"
    __table_args__ = (
        Index("idx_verify_override_advisory", "advisory_id"),
        Index("idx_verify_override_org_created", "org_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    advisory_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("verification_advisories.id", ondelete="CASCADE"),
        nullable=False,
    )
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    chain_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )

    advisory = relationship(
        "VerificationAdvisory",
        back_populates="overrides",
    )


class GovernanceConfig(Base):
    """
    Per-organisation configuration for the governance sidecar.

    Stores fail-open preference, handshake mode, and IDE-specific
    overrides so the sidecar can self-configure at startup.
    """

    __tablename__ = "governance_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    fail_open: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="true",
    )
    default_mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=PolicyMode.MONITOR.value,
    )

    ide_overrides: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
        server_default="{}",
    )
    blocked_commands: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
        server_default="[]",
    )
    allowed_domains: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
        server_default="[]",
    )

    # AI Engineering Metrics: configurable feature tag extraction patterns per org.
    # JSON array of [regex_pattern, replacement] pairs applied to branch_name.
    # Example: [["^(?:feature|feat)/([A-Z]+-\\d+)", "\\1"]]
    feature_tag_patterns: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
        server_default="[]",
    )

    # Hourly rate for developer cost calculations (USD).
    developer_hourly_rate_usd: Mapped[Optional[float]] = mapped_column(
        Numeric(8, 2),
        nullable=True,
    )

    # Brain verify agent advisory blocking (migration 041).
    verification_blocking_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
    )
    verification_block_threshold: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="50",
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
