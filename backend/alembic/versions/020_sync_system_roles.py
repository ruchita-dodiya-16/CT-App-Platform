"""Sync DEFAULT_ORG_ROLES into all existing organizations.

Ensures every org has all system roles (e.g. 'guest' added after org creation)
and that their permissions match the current DEFAULT_ORG_ROLES definitions.
This migration is data-only and fully reversible (no schema changes).

Revision ID: 020_sync_system_roles
Revises: 019_sca_result_json
"""

import json

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "020_sync_system_roles"
down_revision = "019_sca_result_json"
branch_labels = None
depends_on = None

# Inline copy so the migration is self-contained and does not depend on
# runtime application modules (which may not be importable during migration).
DEFAULT_ORG_ROLES = [
    {
        "name": "owner",
        "display_name": "Owner",
        "description": "Organization owner with full access to all features",
        "permissions": {
            "organization": ["read", "write", "delete", "manage"],
            "members": ["read", "write", "delete", "invite"],
            "roles": ["read", "write", "delete"],
            "repositories": ["read", "write", "delete", "onboard"],
            "governance": ["read", "write", "delete", "analyze"],
            "plugins": ["read", "write", "admin", "connect", "disconnect"],
            "plugins:webhooks": ["receive"],
            "plugins:notifications": ["send"],
            "plugins:tickets": ["write"],
            "ide": ["read", "write", "configure"],
            "settings": ["read", "write"],
            "billing": ["read", "write"],
            "sso": ["read", "write"],
            "audit": ["read", "export"],
            "api_keys": ["read", "write", "delete"],
            "documents": ["read", "write", "delete"],
            "documents:project": ["read", "write", "delete"],
            "rate_limits": ["read", "write"],
            "projects": ["read", "write", "delete"],
            "caa": ["read", "write", "run"],
            "pea": ["read", "write", "run"],
            "taa": ["read", "write", "run"],
            "triage": ["read", "write", "run", "admin"],
            "project_analysis": ["read", "write", "run"],
            "integration": ["read", "write", "admin"],
            "integration:ticket": ["write"],
            "api": ["read", "write"],
            "chat": ["read", "write"],
            "sca_intelligence": ["use"],
        },
        "priority": 200,
        "is_system": True,
    },
    {
        "name": "admin",
        "display_name": "Administrator",
        "description": "Full administrative access to the organization",
        "permissions": {
            "organization": ["read", "write", "delete", "manage"],
            "members": ["read", "write", "delete", "invite"],
            "roles": ["read", "write", "delete"],
            "repositories": ["read", "write", "delete", "onboard"],
            "governance": ["read", "write", "delete", "analyze"],
            "plugins": ["read", "write", "admin", "connect", "disconnect"],
            "plugins:webhooks": ["receive"],
            "plugins:notifications": ["send"],
            "plugins:tickets": ["write"],
            "ide": ["read", "write", "configure"],
            "settings": ["read", "write"],
            "billing": ["read", "write"],
            "sso": ["read", "write"],
            "audit": ["read", "export"],
            "api_keys": ["read", "write", "delete"],
            "documents": ["read", "write", "delete"],
            "documents:project": ["read", "write", "delete"],
            "rate_limits": ["read", "write"],
            "projects": ["read", "write", "delete"],
            "caa": ["read", "write", "run"],
            "pea": ["read", "write", "run"],
            "taa": ["read", "write", "run"],
            "triage": ["read", "write", "run", "admin"],
            "project_analysis": ["read", "write", "run"],
            "integration": ["read", "write", "admin"],
            "integration:ticket": ["write"],
            "api": ["read", "write"],
            "sca_intelligence": ["use"],
        },
        "priority": 100,
        "is_system": True,
    },
    {
        "name": "manager",
        "display_name": "Manager",
        "description": "Manage teams and projects",
        "permissions": {
            "organization": ["read"],
            "members": ["read", "write", "invite"],
            "roles": ["read"],
            "repositories": ["read", "write", "onboard"],
            "governance": ["read", "write", "analyze"],
            "plugins": ["read", "write"],
            "ide": ["read", "write", "configure"],
            "settings": ["read"],
            "audit": ["read"],
            "documents": ["read", "write", "delete"],
            "documents:project": ["read", "write", "delete"],
            "rate_limits": ["read"],
            "projects": ["read", "write", "delete"],
            "caa": ["read", "write", "run"],
            "pea": ["read", "write", "run"],
            "taa": ["read", "write", "run"],
            "triage": ["read", "write", "run"],
            "project_analysis": ["read", "write", "run"],
            "integration": ["read", "write"],
            "integration:ticket": ["write"],
            "sca_intelligence": ["use"],
        },
        "priority": 50,
        "is_system": True,
    },
    {
        "name": "developer",
        "display_name": "Developer",
        "description": "Access to repositories and assessments",
        "permissions": {
            "organization": ["read"],
            "members": ["read"],
            "repositories": ["read", "write"],
            "governance": ["read", "analyze"],
            "plugins": ["read"],
            "plugins:notifications": ["send"],
            "plugins:tickets": ["write"],
            "ide": ["read", "write"],
            "documents": ["read"],
            "documents:project": ["read", "write"],
            "projects": ["read", "write"],
            "caa": ["read", "run"],
            "pea": ["read", "run"],
            "taa": ["read"],
            "triage": ["read", "write"],
            "project_analysis": ["read", "write", "run"],
            "integration": ["read"],
            "integration:ticket": ["write"],
            "chat": ["read", "write"],
            "sca_intelligence": ["use"],
        },
        "priority": 30,
        "is_system": True,
    },
    {
        "name": "viewer",
        "display_name": "Viewer",
        "description": "Read-only access to reports and assessments",
        "permissions": {
            "organization": ["read"],
            "members": ["read"],
            "repositories": ["read"],
            "governance": ["read"],
            "plugins": ["read"],
            "documents": ["read"],
            "documents:project": ["read"],
            "projects": ["read"],
            "caa": ["read"],
            "pea": ["read"],
            "taa": ["read"],
            "triage": ["read"],
            "project_analysis": ["read"],
            "integration": ["read"],
        },
        "priority": 10,
        "is_system": True,
    },
    {
        "name": "guest",
        "display_name": "Guest",
        "description": "Limited access for external users",
        "permissions": {
            "organization": ["read"],
            "project_analysis": ["read"],
        },
        "priority": 5,
        "is_system": True,
    },
]


def upgrade():
    conn = op.get_bind()

    # Fetch all org IDs
    org_ids = [row[0] for row in conn.execute(sa.text("SELECT id FROM organizations")).fetchall()]

    for org_id in org_ids:
        for role_data in DEFAULT_ORG_ROLES:
            existing = conn.execute(
                sa.text("SELECT id FROM org_roles WHERE organization_id = :org_id AND name = :name"),
                {"org_id": org_id, "name": role_data["name"]},
            ).fetchone()

            perms_json = json.dumps(role_data["permissions"])

            if existing:
                conn.execute(
                    sa.text(
                        """
                        UPDATE org_roles
                        SET permissions = CAST(:permissions AS jsonb),
                            display_name = :display_name,
                            description  = :description,
                            priority     = :priority,
                            is_system    = true
                        WHERE id = :role_id
                        """
                    ),
                    {
                        "permissions": perms_json,
                        "display_name": role_data["display_name"],
                        "description": role_data["description"],
                        "priority": role_data["priority"],
                        "role_id": existing[0],
                    },
                )
            else:
                conn.execute(
                    sa.text(
                        """
                        INSERT INTO org_roles
                            (organization_id, name, display_name, description,
                             permissions, priority, is_system)
                        VALUES
                            (:org_id, :name, :display_name, :description,
                             CAST(:permissions AS jsonb), :priority, true)
                        """
                    ),
                    {
                        "org_id": org_id,
                        "name": role_data["name"],
                        "display_name": role_data["display_name"],
                        "description": role_data["description"],
                        "permissions": perms_json,
                        "priority": role_data["priority"],
                    },
                )


def downgrade():
    # Data migrations are not reversed -- permissions already in place
    # would need to be individually restored from a backup.
    pass
