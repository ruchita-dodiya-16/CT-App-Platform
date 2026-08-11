"""
AI Engineering Metrics database models (Phase 1 + Phase 2 + Phase 3).

Provides:
- DevSession: tracks developer coding sessions keyed on conversation_id
- CodeAttribution: Agent Trace v0.1 line-level AI/human attribution
- MetricsSnapshot: pre-computed metric materialization for dashboard performance
- TraceRelationship: Context Graph seed adjacency table
- PRLineage: fix/enhancement chain correlation between PRs
- DashboardPreference: per-user dashboard layout, widgets, groups, persona
"""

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
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class DevSession(Base):
    """
    Developer coding session keyed on conversation_id + workspace_path.

    Created on first AgentTrace for a conversation_id, updated on each
    subsequent trace, finalized when session stop event is received or
    stale timeout (2h without activity) triggers the cleanup task.
    """

    __tablename__ = "dev_sessions"
    __table_args__ = (
        Index("idx_dev_session_org_user", "org_id", "user_id"),
        Index("idx_dev_session_conversation", "conversation_id"),
        Index("idx_dev_session_started", "started_at"),
        UniqueConstraint("conversation_id", name="uq_dev_session_conversation_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Canonical session identifier from IDE (one per conversation/tab)
    conversation_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    workspace_path: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    ide_source: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )

    # Timestamps
    started_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        nullable=True,
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )

    # Running counters (incremented on each trace)
    total_traces: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    total_input_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    total_output_tokens: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    total_cost_usd: Mapped[float] = mapped_column(
        Numeric(12, 6),
        nullable=False,
        server_default="0",
    )

    # Status: active | completed | stale
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="active",
    )

    # ── Phase 1 Enhancement columns ───────────────────────────────────
    # Session mode / type
    composer_mode: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )
    is_background_agent: Mapped[Optional[bool]] = mapped_column(
        Boolean,
        nullable=True,
    )
    end_reason: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    session_duration_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Aggregated analytics (computed on finalize or incrementally)
    dominant_intent: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    context_compactions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    total_tool_calls: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    total_file_edits: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )
    subagent_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )

    # LLM-enriched fields (async Celery, nullable until populated)
    work_category: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    work_summary: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    effectiveness_score: Mapped[Optional[float]] = mapped_column(
        Numeric(3, 2),
        nullable=True,
    )


class CodeAttribution(Base):
    """
    Line-level AI/human code attribution, aligned with Agent Trace v0.1 spec.

    Records which lines in a committed file were AI-generated vs human-written,
    enabling AI code ratio, survival analysis, and defect correlation.
    Populated via the MCP report_agent_trace tool and POST /v1/metrics/agent-trace.
    """

    __tablename__ = "code_attributions"
    __table_args__ = (
        Index("idx_code_attr_org_repo", "org_id", "repo_name"),
        Index("idx_code_attr_conversation", "conversation_id"),
        Index("idx_code_attr_commit", "commit_sha"),
        Index("idx_code_attr_pr", "pr_number"),
        Index("idx_code_attr_file", "file_path"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Session linkage
    conversation_id: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    # Repository context
    repo_name: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
    )
    file_path: Mapped[str] = mapped_column(
        String(1000),
        nullable=False,
    )
    start_line: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )
    end_line: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Attribution
    contributor_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="ai",
    )
    model_id: Mapped[Optional[str]] = mapped_column(
        String(250),
        nullable=True,
    )

    # Branch linkage
    branch_name: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        index=True,
    )

    # Line count breakdown
    ai_line_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        server_default="0",
    )
    total_line_count: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        server_default="0",
    )

    # Commit/PR linkage
    content_hash: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
    )
    commit_sha: Mapped[Optional[str]] = mapped_column(
        String(40),
        nullable=True,
    )
    pr_number: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Code survival tracking (updated by weekly Celery task)
    survival_30d: Mapped[Optional[bool]] = mapped_column(
        Boolean,
        nullable=True,
    )
    survival_60d: Mapped[Optional[bool]] = mapped_column(
        Boolean,
        nullable=True,
    )
    survival_90d: Mapped[Optional[bool]] = mapped_column(
        Boolean,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )


class MetricsSnapshot(Base):
    """
    Pre-computed metric snapshots for dashboard performance.

    Materialized every 15 minutes by the Celery periodic task.
    Stores both scalar values and complex JSON payloads per metric/dimension.
    """

    __tablename__ = "metrics_snapshots"
    __table_args__ = (
        Index("idx_snapshot_org_category", "org_id", "metric_category"),
        Index("idx_snapshot_org_period", "org_id", "period_start", "period_end"),
        Index("idx_snapshot_computed", "computed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Metric identity
    metric_category: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    metric_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # Optional dimension breakdown (e.g. team_id=5, model_id=claude-opus)
    dimension_key: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    dimension_value: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )

    # Value storage: scalar for simple numbers, JSON for complex data
    value_numeric: Mapped[Optional[float]] = mapped_column(
        Numeric(16, 4),
        nullable=True,
    )
    value_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )

    # Period this snapshot covers
    period_start: Mapped[datetime] = mapped_column(
        nullable=False,
    )
    period_end: Mapped[datetime] = mapped_column(
        nullable=False,
    )
    computed_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )


class TraceRelationship(Base):
    """
    Lightweight adjacency table for the Context Graph seed.

    Stores typed relationships between entities (traces, sessions, file edits,
    commits, PRs). When the full Context Graph arrives, these rows migrate
    directly into graph edges. No graph DB needed now.
    """

    __tablename__ = "trace_relationships"
    __table_args__ = (
        Index("idx_trace_rel_org", "org_id"),
        Index("idx_trace_rel_source", "source_type", "source_id"),
        Index("idx_trace_rel_target", "target_type", "target_id"),
        Index("idx_trace_rel_relationship", "relationship"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    source_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    source_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    target_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    target_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    relationship: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    metadata_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
    )


class PRLineage(Base):
    """
    Fix/enhancement chain linking child PRs to their parent feature PRs.

    Enables tracking total cost-of-ownership per feature: original development
    cost + cost of subsequent fixes + cost of enhancements.

    Detection is layered (IDE traces -> PR metadata -> diff overlap) so links
    are captured whether the fix was AI-assisted or manually coded.
    """

    __tablename__ = "pr_lineage"
    __table_args__ = (
        Index("ix_pr_lineage_org_id", "org_id"),
        Index("ix_pr_lineage_child_pr_id", "child_pr_id"),
        Index("ix_pr_lineage_parent_pr_id", "parent_pr_id"),
        Index("ix_pr_lineage_parent_feature_tag", "parent_feature_tag"),
        UniqueConstraint("child_pr_id", "parent_pr_id", name="uq_pr_lineage_child_parent"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    child_pr_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pr_analysis_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_pr_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pr_analysis_runs.id", ondelete="CASCADE"),
        nullable=False,
    )

    lineage_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    detection_method: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    confidence: Mapped[float] = mapped_column(
        Numeric(3, 2),
        nullable=False,
    )

    parent_feature_tag: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    child_feature_tag: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    details_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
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


class DashboardView(Base):
    """
    Dynamic dashboard view category tab.

    Replaces the hardcoded EM/VP/CISO persona system. Each view has a label,
    scope (org-wide or personal), optional template seed, and visibility rules.

    Org-scoped views (scope='org') are visible to all org members whose role
    appears in visibility_json.roles. Personal views (scope='personal') are
    visible only to owner_user_id.

    Each view links to DashboardPreference via:
        dashboard_key = f'view_{view.id}'
    """

    __tablename__ = "dashboard_views"
    __table_args__ = (
        Index("ix_dashboard_views_org_id", "org_id"),
        Index("ix_dashboard_views_org_scope", "org_id", "scope"),
        Index("ix_dashboard_views_owner", "owner_user_id"),
        UniqueConstraint(
            "org_id",
            "owner_user_id",
            "slug",
            name="uq_dashboard_views_slug",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    # NULL for org-scoped views; set for personal views
    owner_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )

    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    icon: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    # 'org' | 'personal'
    scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="org",
    )
    sort_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default="0",
    )

    # 'engineering' | 'management' | 'security' | None
    template_key: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # for org tabs: {"roles": ["owner","admin","manager"], "member_ids": []}
    visibility_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_by: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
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


class DashboardPreference(Base):
    """
    Per-user, per-dashboard layout preferences.

    Stores widget positions (react-grid-layout format), widget configs,
    user-defined groups, and the active persona (em|vp|ciso|custom).
    One row per (user_id, org_id, dashboard_key) enforced by unique constraint.

    For dynamic view tabs (migration 033), dashboard_key = f'view_{view_id}'.
    """

    __tablename__ = "dashboard_preferences"
    __table_args__ = (
        Index("ix_dashboard_pref_user_org", "user_id", "org_id"),
        Index("ix_dashboard_pref_org", "org_id"),
        UniqueConstraint(
            "user_id",
            "org_id",
            "dashboard_key",
            name="uq_dashboard_pref_user_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    dashboard_key: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        server_default="engineering_metrics",
    )

    # react-grid-layout compatible array: [{i, x, y, w, h, minW, minH}, ...]
    layout_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=False,
        server_default="[]",
    )

    # Widget config list: [{id, type, title, size, settings, groupId}, ...]
    widgets_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=False,
        server_default="[]",
    )

    # User-defined widget groups: [{id, title, order, collapsed}, ...]
    groups_json: Mapped[Optional[dict]] = mapped_column(
        JSON,
        nullable=True,
    )

    # em | vp | ciso | custom
    persona: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
    )

    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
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
