"""Canonical RBAC permission definitions.

PERMISSION_CATEGORIES and SYSTEM_PERMISSION_GROUPS live here.
DEFAULT_ORG_ROLES is defined in core.constants (the single source of
truth used at runtime for org creation) and re-exported here for
convenience.

Keep in sync with the frontend ``constants/permissions.js``.
"""

from __future__ import annotations

from typing import Dict, List

from core.constants import DEFAULT_ORG_ROLES  # noqa: F401 -- re-export

# ── Permission Categories ─────────────────────────────────────────────
# Each category defines a resource and its allowed actions.

PERMISSION_CATEGORIES: Dict[str, dict] = {
    "organization": {
        "label": "Organization",
        "description": "Organization-level management",
        "permissions": ["read", "write", "manage", "delete"],
    },
    "members": {
        "label": "Members",
        "description": "Team member management",
        "permissions": ["read", "write", "invite", "delete"],
    },
    "roles": {
        "label": "Roles & Permission Groups",
        "description": "Role, permission group, and permission management",
        "permissions": ["read", "write", "delete"],
    },
    "projects": {
        "label": "Projects",
        "description": "Project management (multi-repo containers)",
        "permissions": ["read", "write", "delete"],
    },
    "repositories": {
        "label": "Repositories",
        "description": "Code repository access and onboarding",
        "permissions": ["read", "write", "onboard", "delete"],
    },
    "governance": {
        "label": "Governance",
        "description": "Policies, hooks, telemetry, and compliance",
        "permissions": ["read", "write", "delete", "analyze"],
    },
    "plugins": {
        "label": "Plugins",
        "description": "Plugin connection and management",
        "permissions": ["read", "write", "admin", "connect", "disconnect"],
    },
    "plugins:webhooks": {
        "label": "Plugin Webhooks",
        "description": "Inbound webhook processing",
        "permissions": ["receive"],
    },
    "plugins:notifications": {
        "label": "Plugin Notifications",
        "description": "Send notifications via chat plugins",
        "permissions": ["send"],
    },
    "plugins:tickets": {
        "label": "Plugin Tickets",
        "description": "Create tickets via ticket orchestration plugins",
        "permissions": ["write"],
    },
    "ide": {
        "label": "IDE Sessions",
        "description": "IDE extension setup, sessions, and hook configuration",
        "permissions": ["read", "write", "configure"],
    },
    "settings": {
        "label": "Settings",
        "description": "Organization settings",
        "permissions": ["read", "write"],
    },
    "billing": {
        "label": "Billing",
        "description": "Billing and subscription management",
        "permissions": ["read", "write"],
    },
    "sso": {
        "label": "SSO",
        "description": "Single Sign-On configuration",
        "permissions": ["read", "write"],
    },
    "audit": {
        "label": "Audit Logs",
        "description": "Activity and audit trail",
        "permissions": ["read", "export"],
    },
    "api_keys": {
        "label": "API Keys",
        "description": "API key management and programmatic access",
        "permissions": ["read", "write", "delete"],
    },
    "documents": {
        "label": "Organization Documents",
        "description": "Organization-level document management (SOPs, policies, compliance)",
        "permissions": ["read", "write", "delete"],
    },
    "documents:project": {
        "label": "Project Documents",
        "description": "Project-scoped document and external link management",
        "permissions": ["read", "write", "delete"],
    },
    "rate_limits": {
        "label": "Rate Limits",
        "description": "Rate limit configuration and monitoring",
        "permissions": ["read", "write"],
    },
}


# ── System Permission Groups ──────────────────────────────────────────
# Named bundles of (resource, action) tuples. Seeded into every org.

SYSTEM_PERMISSION_GROUPS: Dict[str, dict] = {
    "governance_admin": {
        "display_name": "Governance Admin",
        "description": "Full governance access — policies, hooks, and telemetry",
        "is_system": True,
        "permissions": [
            ["governance", "read"],
            ["governance", "write"],
            ["governance", "delete"],
            ["governance", "analyze"],
        ],
    },
    "plugin_manager": {
        "display_name": "Plugin Manager",
        "description": "Connect, configure, and manage all plugins",
        "is_system": True,
        "permissions": [
            ["plugins", "read"],
            ["plugins", "write"],
            ["plugins", "admin"],
            ["plugins", "connect"],
            ["plugins", "disconnect"],
            ["plugins:webhooks", "receive"],
        ],
    },
    "project_lead": {
        "display_name": "Project Lead",
        "description": "Manage projects and their repositories",
        "is_system": True,
        "permissions": [
            ["projects", "read"],
            ["projects", "write"],
            ["projects", "delete"],
            ["repositories", "read"],
            ["repositories", "write"],
            ["repositories", "onboard"],
            ["repositories", "delete"],
        ],
    },
    "ide_user": {
        "display_name": "IDE User",
        "description": "Use IDE extensions and configure hooks",
        "is_system": True,
        "permissions": [
            ["ide", "read"],
            ["ide", "write"],
            ["ide", "configure"],
            ["governance", "read"],
            ["governance", "analyze"],
        ],
    },
    "billing_admin": {
        "display_name": "Billing Admin",
        "description": "Manage billing and subscriptions",
        "is_system": True,
        "permissions": [
            ["billing", "read"],
            ["billing", "write"],
            ["settings", "read"],
        ],
    },
    "auditor": {
        "display_name": "Auditor",
        "description": "Read-only access to audit logs and governance traces",
        "is_system": True,
        "permissions": [
            ["audit", "read"],
            ["audit", "export"],
            ["governance", "read"],
        ],
    },
    "notifier": {
        "display_name": "Notifier",
        "description": "Send notifications and create tickets via plugins",
        "is_system": True,
        "permissions": [
            ["plugins:notifications", "send"],
            ["plugins:tickets", "write"],
            ["plugins", "read"],
        ],
    },
    "document_manager": {
        "display_name": "Document Manager",
        "description": "Manage org and project documents (upload, update, delete)",
        "is_system": True,
        "permissions": [
            ["documents", "read"],
            ["documents", "write"],
            ["documents", "delete"],
            ["documents:project", "read"],
            ["documents:project", "write"],
            ["documents:project", "delete"],
        ],
    },
}


# DEFAULT_ORG_ROLES is imported from core.constants at the top of this
# module and re-exported. Do NOT define a second copy here.


# ── Helper Functions ──────────────────────────────────────────────────


def get_all_permission_keys() -> List[str]:
    """Return all ``resource:action`` permission strings."""
    return [f"{cat}:{action}" for cat, cfg in PERMISSION_CATEGORIES.items() for action in cfg["permissions"]]


def validate_permission(resource: str, action: str) -> bool:
    """Return ``True`` if ``(resource, action)`` is a valid permission."""
    cat = PERMISSION_CATEGORIES.get(resource)
    if not cat:
        return False
    return action in cat["permissions"]


def get_role_permissions(role_name: str) -> dict:
    """Return the default permission dict for a built-in role."""
    for role in DEFAULT_ORG_ROLES:
        if role["name"] == role_name:
            return dict(role.get("permissions", {}))
    return {}


def resolve_permissions(
    role_permissions: dict,
    applied_group_ids: List[int] | None = None,
    custom_groups: List[dict] | None = None,
) -> dict:
    """Merge role permissions with any applied permission groups.

    Returns a combined permission dict.
    """
    merged = dict(role_permissions)
    if not applied_group_ids or not custom_groups:
        return merged

    group_map = {g["id"]: g for g in custom_groups if "id" in g}
    for gid in applied_group_ids:
        group = group_map.get(gid)
        if not group:
            continue
        for perm_pair in group.get("permissions", []):
            resource, action = perm_pair[0], perm_pair[1]
            if resource not in merged:
                merged[resource] = []
            if action not in merged[resource]:
                merged[resource].append(action)
    return merged
