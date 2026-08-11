"""Add org_documents, project_external_links, webhook_subscriptions tables.

Also backfills new RBAC permission categories (documents,
documents:project, rate_limits) into existing org roles.

Revision ID: 004_add_documents_links_webhooks
Revises: 003_plugin_and_session_cols
"""

import json

import sqlalchemy as sa

from alembic import op

revision = "004_add_documents_links_webhooks"
down_revision = "003_plugin_and_session_cols"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── org_documents ──────────────────────────────────────────────────
    op.create_table(
        "org_documents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("original_filename", sa.String(500), nullable=False),
        sa.Column("category", sa.String(50), server_default="Other"),
        sa.Column("content_type", sa.String(100), nullable=True),
        sa.Column("size", sa.Integer, server_default="0"),
        sa.Column("storage_path", sa.String(1000), nullable=False),
        sa.Column(
            "uploaded_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )
    op.create_index("idx_org_doc_org_category", "org_documents", ["org_id", "category"])

    # ── project_external_links ─────────────────────────────────────────
    op.create_table(
        "project_external_links",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("doc_type", sa.String(50), server_default="Other"),
        sa.Column(
            "created_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )
    op.create_index("idx_ext_link_project", "project_external_links", ["project_id"])

    # ── webhook_subscriptions ──────────────────────────────────────────
    op.create_table(
        "webhook_subscriptions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("plugin_id", sa.String(100), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("target_url", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, server_default=sa.text("true")),
        sa.Column("secret", sa.String(500), nullable=True),
        sa.Column(
            "created_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_webhook_sub_org_plugin",
        "webhook_subscriptions",
        ["org_id", "plugin_id"],
    )

    # ── Backfill new permission categories into existing roles ────────
    _backfill_role_permissions()


# Maps role name -> new permission entries to add
_NEW_PERMS = {
    "owner": {
        "documents": ["read", "write", "delete"],
        "documents:project": ["read", "write", "delete"],
        "rate_limits": ["read", "write"],
        "plugins": ["read", "write", "admin", "connect", "disconnect"],
        "ide": ["read", "write", "configure"],
        "api_keys": ["read", "write", "delete"],
        "projects": ["read", "write", "delete"],
        "governance": ["read", "write", "delete", "analyze"],
    },
    "admin": {
        "documents": ["read", "write", "delete"],
        "documents:project": ["read", "write", "delete"],
        "rate_limits": ["read", "write"],
        "plugins": ["read", "write", "admin", "connect", "disconnect"],
        "ide": ["read", "write", "configure"],
        "api_keys": ["read", "write", "delete"],
        "projects": ["read", "write", "delete"],
        "governance": ["read", "write", "delete", "analyze"],
    },
    "manager": {
        "documents": ["read", "write", "delete"],
        "documents:project": ["read", "write", "delete"],
        "rate_limits": ["read"],
        "plugins": ["read", "write"],
        "ide": ["read", "write", "configure"],
        "projects": ["read", "write"],
        "governance": ["read", "write", "analyze"],
    },
    "developer": {
        "documents": ["read"],
        "documents:project": ["read", "write"],
        "plugins": ["read"],
        "ide": ["read", "write"],
        "projects": ["read", "write"],
        "governance": ["read", "analyze"],
    },
    "viewer": {
        "documents": ["read"],
        "documents:project": ["read"],
        "plugins": ["read"],
        "projects": ["read"],
        "governance": ["read"],
    },
}


def _backfill_role_permissions() -> None:
    """Add documents/rate_limits to every existing OrgRole."""
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, name, permissions FROM org_roles")).fetchall()
    for row in rows:
        role_id, role_name, perms_raw = row
        if perms_raw is None:
            continue
        perms = perms_raw if isinstance(perms_raw, dict) else json.loads(perms_raw)
        new_entries = _NEW_PERMS.get(role_name, {})
        changed = False
        for cat, actions in new_entries.items():
            if cat not in perms:
                perms[cat] = actions
                changed = True
        if changed:
            conn.execute(
                sa.text("UPDATE org_roles SET permissions = :p WHERE id = :id"),
                {"p": json.dumps(perms), "id": role_id},
            )


def downgrade() -> None:
    op.drop_index("idx_webhook_sub_org_plugin", "webhook_subscriptions")
    op.drop_table("webhook_subscriptions")
    op.drop_index("idx_ext_link_project", "project_external_links")
    op.drop_table("project_external_links")
    op.drop_index("idx_org_doc_org_category", "org_documents")
    op.drop_table("org_documents")
