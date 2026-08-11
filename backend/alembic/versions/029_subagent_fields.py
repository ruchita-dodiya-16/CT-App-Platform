"""Add subagent_type and modified_files_count to agent_traces.

Fills the two gaps identified in the hook→schema→DB compatibility audit:

  - subagent_type: which subagent/tool type fired (bash_tool, write_tool, etc.)
    Sent by Cursor on subagentStart/subagentStop and Claude on SubagentStart/Stop.

  - modified_files_count: number of files the agent touched in this turn.
    Derived from the modified_files array sent on afterFileEdit (always 1)
  and
    subagentStop (len of list).  Avoids storing large JSON arrays per trace.

Revision ID: 028_subagent_fields
Revises: 027_pr_phase2_columns
"""

import sqlalchemy as sa

from alembic import op

revision = "029_subagent_fields"
down_revision = "028_pr_phase2_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_traces",
        sa.Column("subagent_type", sa.String(50), nullable=True),
    )
    op.create_index("idx_trace_subagent_type", "agent_traces", ["subagent_type"])
    op.add_column(
        "agent_traces",
        sa.Column("modified_files_count", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_traces", "modified_files_count")
    op.drop_index("idx_trace_subagent_type", table_name="agent_traces")
    op.drop_column("agent_traces", "subagent_type")
