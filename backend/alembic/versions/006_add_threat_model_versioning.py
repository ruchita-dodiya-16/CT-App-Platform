"""Add threat model versioning tables.

Revision ID: 006_add_threat_model_versioning
Revises: 005_seed_subscription_plans
"""

import sqlalchemy as sa

from alembic import op

revision = "006_add_threat_model_versioning"
down_revision = "005_seed_subscription_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "threat_model_baselines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("architecture_mermaid", sa.Text(), nullable=True),
        sa.Column(
            "threat_model_json",
            sa.JSON(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "finding_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_by",
            sa.String(255),
            nullable=False,
            server_default="system",
        ),
        sa.UniqueConstraint(
            "project_id",
            "version",
            name="uq_baseline_project_version",
        ),
        sa.Index("idx_baseline_project", "project_id"),
    )

    op.create_table(
        "pr_threat_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column(
            "pr_url",
            sa.String(1000),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "repo_full_name",
            sa.String(500),
            nullable=False,
            server_default="",
        ),
        sa.Column("baseline_version", sa.Integer(), nullable=False),
        sa.Column("pr_threat_model_json", sa.JSON(), nullable=True),
        sa.Column("drift_json", sa.JSON(), nullable=True),
        sa.Column("recommendation_json", sa.JSON(), nullable=True),
        sa.Column(
            "recommendation_action",
            sa.String(50),
            nullable=False,
            server_default="review",
        ),
        sa.Column(
            "status",
            sa.String(50),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Index(
            "idx_pr_assessment_project_pr",
            "project_id",
            "pr_number",
        ),
    )


def downgrade() -> None:
    op.drop_table("pr_threat_assessments")
    op.drop_table("threat_model_baselines")
