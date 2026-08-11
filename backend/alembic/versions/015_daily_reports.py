"""Daily reports table for the observability digest pipeline.

Revision ID: 015_daily_reports
Revises: 014_baseline_analysis_runs

Adds:
- ``daily_reports`` table: one row per calendar day, storing the digest
  generation timestamp, a JSON snapshot of all metrics, and the URL/path
  of the rendered HTML artefact (local filesystem or S3).
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "015_daily_reports"
down_revision = "014_baseline_analysis_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "report_date",
            sa.Date,
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "metrics_json",
            JSONB,
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "artifact_url",
            sa.Text,
            nullable=False,
            server_default=sa.text("''"),
        ),
    )


def downgrade() -> None:
    op.drop_table("daily_reports")
