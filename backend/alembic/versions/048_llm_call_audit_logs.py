"""Add LLM call audit logs table.

Every LLM call through ai_runtime.llm_router is recorded here for
compliance, debugging, cost tracking, and trace correlation.

Revision ID: 048_llm_call_audit_logs
Revises: 047_pr_assessment_repo_uniq
"""

import sqlalchemy as sa

from alembic import op

revision = "048_llm_call_audit_logs"
down_revision = "047_pr_assessment_repo_uniq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_call_audit_logs",
        # Primary key
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        # Trace correlation IDs
        sa.Column("call_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("span_id", sa.String(length=32), nullable=True),
        sa.Column("langsmith_run_id", sa.String(length=64), nullable=True),
        sa.Column("litellm_request_id", sa.String(length=128), nullable=True),
        # Business context
        sa.Column("org_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("repo_id", sa.String(length=64), nullable=True),
        sa.Column("feature_name", sa.String(length=100), nullable=False, server_default="unknown"),
        sa.Column("agent_key", sa.String(length=100), nullable=False, server_default="unknown"),
        sa.Column("pipeline_stage", sa.String(length=100), nullable=False, server_default="unknown"),
        sa.Column("purpose", sa.Text(), nullable=False, server_default=""),
        # Model / routing
        sa.Column("model_alias", sa.String(length=100), nullable=False),
        sa.Column("resolved_model", sa.String(length=200), nullable=True),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("profile_id", sa.String(length=100), nullable=False, server_default="default"),
        sa.Column("routing_mode", sa.String(length=50), nullable=False, server_default="litellm_proxy"),
        # Fallback
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("fallback_from", sa.String(length=200), nullable=True),
        sa.Column("fallback_to", sa.String(length=200), nullable=True),
        # Request type
        sa.Column("request_type", sa.String(length=30), nullable=False, server_default="chat"),
        # Content (redacted in production)
        sa.Column("prompt_hash", sa.String(length=64), nullable=True),
        sa.Column("prompt_preview_redacted", sa.Text(), nullable=True),
        sa.Column("response_hash", sa.String(length=64), nullable=True),
        sa.Column("raw_prompt_allowed", sa.Boolean(), nullable=False, server_default="false"),
        # Status
        sa.Column("status", sa.String(length=30), nullable=False, server_default="success"),
        sa.Column("error_type", sa.String(length=100), nullable=True),
        sa.Column("error_message_redacted", sa.Text(), nullable=True),
        # Usage & cost
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Numeric(precision=12, scale=8), nullable=True),
        # Timing
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # Indexes for common query patterns
    op.create_index("ix_llm_audit_call_id", "llm_call_audit_logs", ["call_id"], unique=True)
    op.create_index("ix_llm_audit_trace_id", "llm_call_audit_logs", ["trace_id"])
    op.create_index("ix_llm_audit_org_id", "llm_call_audit_logs", ["org_id"])
    op.create_index("ix_llm_audit_project_id", "llm_call_audit_logs", ["project_id"])
    op.create_index("ix_llm_audit_feature_name", "llm_call_audit_logs", ["feature_name"])
    op.create_index("ix_llm_audit_agent_key", "llm_call_audit_logs", ["agent_key"])
    op.create_index("ix_llm_audit_created_at", "llm_call_audit_logs", ["created_at"])
    op.create_index("ix_llm_audit_status", "llm_call_audit_logs", ["status"])
    op.create_index("ix_llm_audit_model_alias", "llm_call_audit_logs", ["model_alias"])
    op.create_index("ix_llm_audit_langsmith_run_id", "llm_call_audit_logs", ["langsmith_run_id"])


def downgrade() -> None:
    op.drop_index("ix_llm_audit_langsmith_run_id", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_model_alias", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_status", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_created_at", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_agent_key", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_feature_name", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_project_id", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_org_id", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_trace_id", table_name="llm_call_audit_logs")
    op.drop_index("ix_llm_audit_call_id", table_name="llm_call_audit_logs")
    op.drop_table("llm_call_audit_logs")
