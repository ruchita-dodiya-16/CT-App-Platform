"""034 performance indexes for metrics queries

Revision ID: 035_perf_indexes
Revises: 034_dashboard_views
Create Date: 2026-05-15

Adds missing composite indexes identified during query performance audit:

1. code_attributions (org_id, created_at) — used by every get_code_attribution
   time-range query; without it Postgres falls back to an org_id-only scan or
   sequential scan, reading far more pages than necessary.

2. agent_traces (org_id, feature_tag, created_at) — supports get_feature_metrics
   which always filters on all three columns.

3. agent_traces (org_id, user_id, created_at) — supports get_developer_metrics and
   list_developers aggregation queries which always filter by org + user + period.
"""

from __future__ import annotations

from alembic import op

revision = "035_perf_indexes"
down_revision = "034_dashboard_views"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # code_attributions: org_id + created_at time-range queries
    op.create_index(
        "idx_code_attr_org_created",
        "code_attributions",
        ["org_id", "created_at"],
        unique=False,
        postgresql_using="btree",
    )

    # agent_traces: feature_tag queries always pair with org_id + created_at
    op.create_index(
        "idx_trace_org_feature_created",
        "agent_traces",
        ["org_id", "feature_tag", "created_at"],
        unique=False,
        postgresql_using="btree",
        postgresql_where="feature_tag IS NOT NULL",
    )

    # agent_traces: developer-level queries always pair org_id + user_id + created_at
    op.create_index(
        "idx_trace_org_user_created",
        "agent_traces",
        ["org_id", "user_id", "created_at"],
        unique=False,
        postgresql_using="btree",
        postgresql_where="user_id IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_index("idx_trace_org_user_created", table_name="agent_traces")
    op.drop_index("idx_trace_org_feature_created", table_name="agent_traces")
    op.drop_index("idx_code_attr_org_created", table_name="code_attributions")
