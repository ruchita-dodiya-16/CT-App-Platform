"""Agent Decision Trail: store content artifacts on agent_traces.

Adds columns that record *what* the coding agent actually did:
  - prompt_text:      the raw instruction submitted (beforeSubmitPrompt / UserPromptSubmit)
  - code_snippet:     edited code content (afterFileEdit / PostToolUse)
  - exit_code:        shell/tool exit status (afterShellExecution / PostToolUse)
  - thought_summary:  agent reasoning text (afterAgentThought)
  - pr_phase:         pre_pr | post_pr label (back-filled by link_traces_to_pr task)

Revision ID: 029_agent_decision_trail
Revises: 028_subagent_fields
"""

import sqlalchemy as sa

from alembic import op

revision = "030_agent_decision_trail"
down_revision = "029_subagent_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Content capture columns
    op.add_column(
        "agent_traces",
        sa.Column("prompt_text", sa.String(4000), nullable=True),
    )
    op.add_column(
        "agent_traces",
        sa.Column("code_snippet", sa.String(8000), nullable=True),
    )
    op.add_column(
        "agent_traces",
        sa.Column("exit_code", sa.Integer(), nullable=True),
    )
    op.add_column(
        "agent_traces",
        sa.Column("thought_summary", sa.String(500), nullable=True),
    )
    # PR phase label — populated async by link_traces_to_pr Celery task
    op.add_column(
        "agent_traces",
        sa.Column("pr_phase", sa.String(10), nullable=True),
    )
    op.create_index("idx_trace_pr_phase", "agent_traces", ["pr_phase"])


def downgrade() -> None:
    op.drop_index("idx_trace_pr_phase", table_name="agent_traces")
    op.drop_column("agent_traces", "pr_phase")
    op.drop_column("agent_traces", "thought_summary")
    op.drop_column("agent_traces", "exit_code")
    op.drop_column("agent_traces", "code_snippet")
    op.drop_column("agent_traces", "prompt_text")
