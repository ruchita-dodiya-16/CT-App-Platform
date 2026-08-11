"""AI Engineering Metrics - Phase 1 schema additions.

Revision ID: 025_engineering_metrics
Revises: 024_add_project_environment

Adds:
- 10 new columns on agent_traces (model_id, input_tokens, output_tokens,
  estimated_cost_usd, generation_outcome, prompt_hash, retry_of_trace_id,
  hook_latency_ms, feature_tag, workspace_path, conversation_id)
- 2 new columns on governance_configs (feature_tag_patterns, developer_hourly_rate_usd)
- New table: dev_sessions
- New table: code_attributions
- New table: metrics_snapshots
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "026_engineering_metrics"
down_revision = "025_brain_outbox_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Extend agent_traces ────────────────────────────────────────────
    op.add_column("agent_traces", sa.Column("conversation_id", sa.String(255), nullable=True))
    op.add_column("agent_traces", sa.Column("workspace_path", sa.String(500), nullable=True))
    op.add_column("agent_traces", sa.Column("model_id", sa.String(250), nullable=True))
    op.add_column("agent_traces", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column(
        "agent_traces",
        sa.Column("estimated_cost_usd", sa.Numeric(precision=12, scale=6), nullable=True),
    )
    op.add_column("agent_traces", sa.Column("generation_outcome", sa.String(20), nullable=True))
    op.add_column("agent_traces", sa.Column("prompt_hash", sa.String(64), nullable=True))
    op.add_column(
        "agent_traces",
        sa.Column(
            "retry_of_trace_id",
            sa.Integer(),
            sa.ForeignKey("agent_traces.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("agent_traces", sa.Column("hook_latency_ms", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("feature_tag", sa.String(255), nullable=True))

    # Indexes for the new agent_traces columns
    op.create_index("idx_trace_model_id", "agent_traces", ["model_id"])
    op.create_index("idx_trace_prompt_hash", "agent_traces", ["prompt_hash"])
    op.create_index("idx_trace_feature_tag", "agent_traces", ["feature_tag"])
    op.create_index("idx_trace_conversation_id", "agent_traces", ["conversation_id"])

    # ── Extend governance_configs ──────────────────────────────────────
    op.add_column(
        "governance_configs",
        sa.Column(
            "feature_tag_patterns",
            JSONB,
            nullable=True,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "governance_configs",
        sa.Column(
            "developer_hourly_rate_usd",
            sa.Numeric(precision=8, scale=2),
            nullable=True,
        ),
    )

    # ── New table: dev_sessions ────────────────────────────────────────
    op.create_table(
        "dev_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("conversation_id", sa.String(255), nullable=False),
        sa.Column("workspace_path", sa.String(500), nullable=True),
        sa.Column("ide_source", sa.String(50), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("total_traces", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "total_cost_usd",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
            server_default="0",
        ),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.UniqueConstraint("conversation_id", name="uq_dev_session_conversation_id"),
    )
    op.create_index("idx_dev_session_org_user", "dev_sessions", ["org_id", "user_id"])
    op.create_index("idx_dev_session_conversation", "dev_sessions", ["conversation_id"])
    op.create_index("idx_dev_session_started", "dev_sessions", ["started_at"])

    # ── New table: code_attributions ──────────────────────────────────
    op.create_table(
        "code_attributions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("conversation_id", sa.String(255), nullable=True),
        sa.Column("repo_name", sa.String(500), nullable=True),
        sa.Column("file_path", sa.String(1000), nullable=False),
        sa.Column("start_line", sa.Integer(), nullable=True),
        sa.Column("end_line", sa.Integer(), nullable=True),
        sa.Column("contributor_type", sa.String(20), nullable=False, server_default="ai"),
        sa.Column("model_id", sa.String(250), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("commit_sha", sa.String(40), nullable=True),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("survival_30d", sa.Boolean(), nullable=True),
        sa.Column("survival_60d", sa.Boolean(), nullable=True),
        sa.Column("survival_90d", sa.Boolean(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_code_attr_org_repo", "code_attributions", ["org_id", "repo_name"])
    op.create_index("idx_code_attr_conversation", "code_attributions", ["conversation_id"])
    op.create_index("idx_code_attr_commit", "code_attributions", ["commit_sha"])
    op.create_index("idx_code_attr_pr", "code_attributions", ["pr_number"])
    op.create_index("idx_code_attr_file", "code_attributions", ["file_path"])

    # ── New table: metrics_snapshots ──────────────────────────────────
    op.create_table(
        "metrics_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("metric_category", sa.String(100), nullable=False),
        sa.Column("metric_name", sa.String(100), nullable=False),
        sa.Column("dimension_key", sa.String(100), nullable=True),
        sa.Column("dimension_value", sa.String(255), nullable=True),
        sa.Column("value_numeric", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("value_json", JSONB, nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_snapshot_org_category",
        "metrics_snapshots",
        ["org_id", "metric_category"],
    )
    op.create_index(
        "idx_snapshot_org_period",
        "metrics_snapshots",
        ["org_id", "period_start", "period_end"],
    )
    op.create_index("idx_snapshot_computed", "metrics_snapshots", ["computed_at"])


def downgrade() -> None:
    # Drop tables in reverse dependency order
    op.drop_table("metrics_snapshots")
    op.drop_table("code_attributions")
    op.drop_table("dev_sessions")

    # Remove governance_configs columns
    op.drop_column("governance_configs", "developer_hourly_rate_usd")
    op.drop_column("governance_configs", "feature_tag_patterns")

    # Remove agent_traces indexes then columns
    op.drop_index("idx_trace_conversation_id", "agent_traces")
    op.drop_index("idx_trace_feature_tag", "agent_traces")
    op.drop_index("idx_trace_prompt_hash", "agent_traces")
    op.drop_index("idx_trace_model_id", "agent_traces")

    op.drop_column("agent_traces", "feature_tag")
    op.drop_column("agent_traces", "hook_latency_ms")
    op.drop_column("agent_traces", "retry_of_trace_id")
    op.drop_column("agent_traces", "prompt_hash")
    op.drop_column("agent_traces", "generation_outcome")
    op.drop_column("agent_traces", "estimated_cost_usd")
    op.drop_column("agent_traces", "output_tokens")
    op.drop_column("agent_traces", "input_tokens")
    op.drop_column("agent_traces", "model_id")
    op.drop_column("agent_traces", "workspace_path")
    op.drop_column("agent_traces", "conversation_id")
