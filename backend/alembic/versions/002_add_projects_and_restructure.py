"""Add Project, OrgPermissionGroup, PluginConfig; update OrgRepository, OrgRole.

Revision ID: 002_add_projects_and_restructure
Revises: 001_initial_v2_schema
"""

import sqlalchemy as sa

from alembic import op

revision = "002_add_projects_and_restructure"
down_revision = "001_initial_v2_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── projects ──────────────────────────────────────────────────────
    op.create_table(
        "projects",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(255), nullable=False),
        sa.Column("description", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(50), server_default="active"),
        sa.Column("settings", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.UniqueConstraint("org_id", "slug", name="uq_project_org_slug"),
    )
    op.create_index("idx_project_org_status", "projects", ["org_id", "status"])

    # ── org_permission_groups ─────────────────────────────────────────
    op.create_table(
        "org_permission_groups",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("permissions", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("is_system", sa.Boolean, server_default=sa.text("false")),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.UniqueConstraint("org_id", "name", name="uq_permission_group_org_name"),
    )
    op.create_index("idx_perm_group_org", "org_permission_groups", ["org_id"])

    # ── plugin_configs ────────────────────────────────────────────────
    op.create_table(
        "plugin_configs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plugin_id", sa.String(100), nullable=False),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), server_default="disconnected"),
        sa.Column("config", sa.JSON, nullable=True),
        sa.Column("credentials", sa.String(2000), nullable=True),
        sa.Column("connected_by", sa.Integer, nullable=True),
        sa.Column("connected_at", sa.DateTime, nullable=True),
        sa.Column("credential_type", sa.String(50), nullable=True),
        sa.Column("credential_status", sa.String(50), server_default="unknown"),
        sa.Column("credential_expires_at", sa.DateTime, nullable=True),
        sa.Column("credential_last_validated", sa.DateTime, nullable=True),
        sa.Column("credential_error", sa.String(500), nullable=True),
        sa.UniqueConstraint("org_id", "plugin_id", name="uq_plugin_org"),
    )
    op.create_index("idx_plugin_org_status", "plugin_configs", ["org_id", "status"])
    op.create_index("idx_plugin_category", "plugin_configs", ["org_id", "category"])

    # ── Alter org_repositories: add project_id FK ─────────────────────
    op.add_column(
        "org_repositories",
        sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("idx_repo_project", "org_repositories", ["project_id"])

    # ── Alter org_roles: add applied_groups JSON column ───────────────
    op.add_column(
        "org_roles",
        sa.Column("applied_groups", sa.JSON, nullable=True, server_default="[]"),
    )

    # ── Missing composite indexes ─────────────────────────────────────
    op.create_index(
        "idx_agent_trace_org_created",
        "agent_traces",
        ["org_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_repo_org_provider_fullname",
        "org_repositories",
        ["organization_id", "provider", "full_name"],
    )


def downgrade() -> None:
    op.drop_index("idx_repo_org_provider_fullname", "org_repositories")
    op.drop_index("idx_agent_trace_org_created", "agent_traces")
    op.drop_column("org_roles", "applied_groups")
    op.drop_index("idx_repo_project", "org_repositories")
    op.drop_column("org_repositories", "project_id")
    op.drop_index("idx_plugin_category", "plugin_configs")
    op.drop_index("idx_plugin_org_status", "plugin_configs")
    op.drop_table("plugin_configs")
    op.drop_index("idx_perm_group_org", "org_permission_groups")
    op.drop_table("org_permission_groups")
    op.drop_index("idx_project_org_status", "projects")
    op.drop_table("projects")
