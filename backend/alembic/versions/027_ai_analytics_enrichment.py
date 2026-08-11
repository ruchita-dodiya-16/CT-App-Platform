"""Phase 1 Enhancement: AI analytics enrichment.

Add prompt intelligence, generation-level identity, context window metrics,
and Context Graph seed table (trace_relationships).

Revision ID: 026_ai_analytics_enrichment
Revises: 025_engineering_metrics
"""

import sqlalchemy as sa

from alembic import op

revision = "027_ai_analytics_enrichment"
down_revision = "026_engineering_metrics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Extend agent_traces with ~16 new columns ──────────────────────
    op.add_column("agent_traces", sa.Column("generation_id", sa.String(255), nullable=True))
    op.add_column("agent_traces", sa.Column("composer_mode", sa.String(20), nullable=True))
    op.add_column("agent_traces", sa.Column("is_background_agent", sa.Boolean(), nullable=True))
    op.add_column("agent_traces", sa.Column("transcript_path", sa.String(500), nullable=True))
    op.add_column("agent_traces", sa.Column("cursor_version", sa.String(50), nullable=True))
    op.add_column("agent_traces", sa.Column("prompt_intent", sa.String(50), nullable=True))
    op.add_column("agent_traces", sa.Column("prompt_complexity", sa.String(20), nullable=True))
    op.add_column("agent_traces", sa.Column("intent_confidence", sa.Numeric(3, 2), nullable=True))
    op.add_column("agent_traces", sa.Column("tool_duration_ms", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("tool_output_summary", sa.String(200), nullable=True))
    op.add_column("agent_traces", sa.Column("stop_status", sa.String(20), nullable=True))
    op.add_column("agent_traces", sa.Column("loop_count", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("context_usage_pct", sa.Numeric(5, 2), nullable=True))
    op.add_column("agent_traces", sa.Column("context_tokens", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("context_window_size", sa.Integer(), nullable=True))
    op.add_column("agent_traces", sa.Column("attachments_count", sa.Integer(), nullable=True))

    op.create_index("idx_trace_generation_id", "agent_traces", ["generation_id"])

    # ── Extend dev_sessions with ~12 new columns ─────────────────────
    op.add_column("dev_sessions", sa.Column("composer_mode", sa.String(20), nullable=True))
    op.add_column("dev_sessions", sa.Column("is_background_agent", sa.Boolean(), nullable=True))
    op.add_column("dev_sessions", sa.Column("end_reason", sa.String(50), nullable=True))
    op.add_column("dev_sessions", sa.Column("session_duration_ms", sa.Integer(), nullable=True))
    op.add_column("dev_sessions", sa.Column("dominant_intent", sa.String(50), nullable=True))
    op.add_column("dev_sessions", sa.Column("context_compactions", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("dev_sessions", sa.Column("total_tool_calls", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("dev_sessions", sa.Column("total_file_edits", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("dev_sessions", sa.Column("subagent_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("dev_sessions", sa.Column("work_category", sa.String(50), nullable=True))
    op.add_column("dev_sessions", sa.Column("work_summary", sa.String(255), nullable=True))
    op.add_column("dev_sessions", sa.Column("effectiveness_score", sa.Numeric(3, 2), nullable=True))

    # ── Create trace_relationships table (Context Graph seed) ────────
    op.create_table(
        "trace_relationships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column("target_type", sa.String(50), nullable=False),
        sa.Column("target_id", sa.String(255), nullable=False),
        sa.Column("relationship", sa.String(50), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_trace_rel_org", "trace_relationships", ["org_id"])
    op.create_index("idx_trace_rel_source", "trace_relationships", ["source_type", "source_id"])
    op.create_index("idx_trace_rel_target", "trace_relationships", ["target_type", "target_id"])
    op.create_index("idx_trace_rel_relationship", "trace_relationships", ["relationship"])


def downgrade() -> None:
    op.drop_table("trace_relationships")

    for col in [
        "composer_mode",
        "is_background_agent",
        "end_reason",
        "session_duration_ms",
        "dominant_intent",
        "context_compactions",
        "total_tool_calls",
        "total_file_edits",
        "subagent_count",
        "work_category",
        "work_summary",
        "effectiveness_score",
    ]:
        op.drop_column("dev_sessions", col)

    op.drop_index("idx_trace_generation_id", table_name="agent_traces")
    for col in [
        "generation_id",
        "composer_mode",
        "is_background_agent",
        "transcript_path",
        "cursor_version",
        "prompt_intent",
        "prompt_complexity",
        "intent_confidence",
        "tool_duration_ms",
        "tool_output_summary",
        "stop_status",
        "loop_count",
        "context_usage_pct",
        "context_tokens",
        "context_window_size",
        "attachments_count",
    ]:
        op.drop_column("agent_traces", col)
