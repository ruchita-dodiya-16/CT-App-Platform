"""
Application constants - Static values used across the platform.

This module contains all constant values that don't change at runtime.
For configurable values, use core/config.py instead.
"""

import os

# ========== JWT Configuration ==========

JWT_SECRET = os.getenv("JWT_SECRET", "dev_secret_change_me")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "24"))


# ========== Agent Types ==========
# These are the security assessment agents available on the platform

AGENT_TYPES = {
    "CAA": {
        "id": "caa",
        "name": "Code Analysis Agent",
        "description": "Automated security code review and vulnerability analysis",
        "permission_prefix": "caa",
    },
    "PEA": {
        "id": "pea",
        "name": "Prompt Enrichment Agent",
        "description": "AI-powered security prompt enhancement",
        "permission_prefix": "pea",
    },
    "TAA": {
        "id": "taa",
        "name": "Threat Analysis Agent",
        "description": "Threat modeling and risk assessment",
        "permission_prefix": "taa",
    },
    "TRIAGE": {
        "id": "triage",
        "name": "Triage Agent",
        "description": "Vulnerability triage and prioritization",
        "permission_prefix": "triage",
    },
    "PROJECT_ANALYSIS": {
        "id": "project_analysis",
        "name": "Project Analysis Agent",
        "description": "Holistic multi-repository architecture and threat analysis",
        "permission_prefix": "project_analysis",
    },
}


# ========== Default Organization Roles ==========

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
            "metrics": ["read", "admin", "export"],
            "sca_intelligence": ["use"],
            # api_keys is included so the feature works when FEATURE_API_KEYS=true;
            # it is stripped via FEATURE_PERMISSION_RESOURCES when the feature is off.
            "api_keys": ["read", "write", "delete"],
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
            "metrics": ["read", "admin", "export"],
            "sca_intelligence": ["use"],
            # api_keys is included so the feature works when FEATURE_API_KEYS=true;
            # it is stripped via FEATURE_PERMISSION_RESOURCES when the feature is off.
            "api_keys": ["read", "write", "delete"],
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
            "metrics": ["read"],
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
            "metrics": ["read"],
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
            "metrics": ["read"],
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


# ========== Feature Flags ==========
# Features that can be enabled/disabled per organization by platform admins.
# When Organization.features is {} (empty), all features default to enabled.
# A feature is disabled only when explicitly set to False.

FEATURES = {
    "repositories": {
        "name": "Repositories",
        "description": "Code repository onboarding and management",
        "tiers": ["free", "starter", "professional", "enterprise"],
    },
    "caa": {
        "name": "Code Analysis",
        "description": "Automated security code review",
        "tiers": ["free", "starter", "professional", "enterprise"],
    },
    "pea": {
        "name": "Prompt Enrichment",
        "description": "AI security prompt enhancement",
        "tiers": ["starter", "professional", "enterprise"],
    },
    "taa": {
        "name": "Threat Analysis",
        "description": "Threat modeling and risk assessment",
        "tiers": ["professional", "enterprise"],
    },
    "triage": {
        "name": "Vulnerability Triage",
        "description": "AI-powered vulnerability triage and prioritization",
        "tiers": ["starter", "professional", "enterprise"],
    },
    "project_analysis": {
        "name": "Project Analysis",
        "description": "Multi-repository architecture and threat modeling",
        "tiers": ["free", "starter", "professional", "enterprise"],
    },
    "integration": {
        "name": "Integrations",
        "description": "Third-party integration provider management",
        "tiers": ["starter", "professional", "enterprise"],
    },
    "settings": {
        "name": "Organization Settings",
        "description": "Organization-level settings management",
        "tiers": ["free", "starter", "professional", "enterprise"],
    },
    "billing": {
        "name": "Billing",
        "description": "Billing and subscription management",
        "tiers": ["free", "starter", "professional", "enterprise"],
    },
    "sso": {
        "name": "Single Sign-On",
        "description": "Enterprise SSO integration",
        "tiers": ["professional", "enterprise"],
    },
    "audit": {
        "name": "Audit Logs",
        "description": "Activity and audit trail access",
        "tiers": ["professional", "enterprise"],
    },
    "api": {
        "name": "API Access",
        "description": "API keys and programmatic access",
        "tiers": ["starter", "professional", "enterprise"],
    },
    "chat": {
        "name": "Chat",
        "description": "Chat and messaging access",
        "tiers": ["starter", "professional", "enterprise"],
    },
    "api_keys": {
        "name": "API Keys",
        "description": "API key creation and management",
        "tiers": ["starter", "professional", "enterprise"],
    },
}


# Maps each feature key to the permission resource(s) it controls.
# When a feature is disabled, all listed resources are stripped from members.
FEATURE_PERMISSION_RESOURCES = {
    "repositories": ["repositories"],
    "caa": ["caa"],
    "pea": ["pea"],
    "taa": ["taa"],
    "triage": ["triage"],
    "project_analysis": ["project_analysis"],
    "integration": ["integration", "integration:ticket"],
    "settings": ["settings"],
    "billing": ["billing"],
    "sso": ["sso"],
    "audit": ["audit"],
    "api": ["api"],
    "chat": ["chat"],
    "api_keys": ["api_keys"],
}


# ========== Subscription Tier Limits ==========

TIER_LIMITS = {
    "free": {
        "max_members": 5,
        "max_repositories": 10,
        "max_groups": 3,
        "max_custom_roles": 0,
        "sso_enabled": False,
        "api_rate_limit": 100,
    },
    "starter": {
        "max_members": 25,
        "max_repositories": 50,
        "max_groups": 10,
        "max_custom_roles": 5,
        "sso_enabled": False,
        "api_rate_limit": 500,
    },
    "professional": {
        "max_members": 100,
        "max_repositories": 200,
        "max_groups": 50,
        "max_custom_roles": 20,
        "sso_enabled": True,
        "api_rate_limit": 2000,
    },
    "enterprise": {
        "max_members": -1,  # Unlimited
        "max_repositories": -1,
        "max_groups": -1,
        "max_custom_roles": -1,
        "sso_enabled": True,
        "api_rate_limit": 10000,
    },
}


# ========== Permission Categories ==========
# Central permission definitions - keep in sync with frontend/src/constants/permissions.js
#
# To add a new permission:
# 1. Add the category here with its permissions
# 2. Update DEFAULT_ORG_ROLES above to include the new permissions for each role
# 3. Update the frontend constants file with matching definitions

PERMISSION_CATEGORIES = {
    "organization": {
        "label": "Organization",
        "description": "Organization-level settings and management",
        "permissions": ["read", "write", "manage", "delete"],
    },
    "members": {
        "label": "Members",
        "description": "Team member management",
        "permissions": ["read", "write", "invite", "delete"],
    },
    "roles": {
        "label": "Roles",
        "description": "Role and permission management",
        "permissions": ["read", "write", "delete"],
    },
    "repositories": {
        "label": "Repositories",
        "description": "Code repository access",
        "permissions": ["read", "write", "onboard", "delete"],
    },
    "caa": {
        "label": "Code Analysis (CAA)",
        "description": "Code Analysis Agent access",
        "permissions": ["read", "write", "run"],
    },
    "pea": {
        "label": "Prompt Enrichment (PEA)",
        "description": "Prompt Enrichment Agent access",
        "permissions": ["read", "write", "run"],
    },
    "taa": {
        "label": "Threat Analysis (TAA)",
        "description": "Threat Analysis Agent access",
        "permissions": ["read", "write", "run"],
    },
    "triage": {
        "label": "Triage",
        "description": "Vulnerability triage and prioritization",
        "permissions": ["read", "write", "run", "admin"],
    },
    "project_analysis": {
        "label": "Project Analysis",
        "description": "Project-level architecture and threat analysis",
        "permissions": ["read", "write", "run"],
    },
    "integration": {
        "label": "Integrations",
        "description": "Integration provider management",
        "permissions": ["read", "write", "admin"],
    },
    "integration:ticket": {
        "label": "Integration Tickets",
        "description": "Create tickets via integrations",
        "permissions": ["write"],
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
    "api": {
        "label": "API Access",
        "description": "API keys and integration",
        "permissions": ["read", "write"],
    },
    "chat": {
        "label": "Chat",
        "description": "Chat and messaging access",
        "permissions": ["read", "write"],
    },
    "sca_intelligence": {
        "label": "SCA Intelligence",
        "description": "AI-augmented dependency intelligence (explanations, remediation, copilot)",
        "permissions": ["use"],
    },
}


# Groups functionality has been removed - custom roles provide the same capability


# ========== Helper Functions ==========


def get_all_permission_keys():
    """Get all permission keys as category:action format."""
    permissions = []
    for category, config in PERMISSION_CATEGORIES.items():
        for action in config["permissions"]:
            permissions.append(f"{category}:{action}")
    return permissions


def validate_permission(category: str, action: str) -> bool:
    """Check if a permission is valid."""
    if category not in PERMISSION_CATEGORIES:
        return False
    return action in PERMISSION_CATEGORIES[category]["permissions"]


def get_role_permissions(role_name: str) -> dict:
    """Get default permissions for a role."""
    for role in DEFAULT_ORG_ROLES:
        if role["name"] == role_name:
            return role.get("permissions", {})
    return {}


def get_disabled_resources(org_features: dict) -> set:
    """Return the set of permission resources disabled by org feature flags.

    An empty dict means all features enabled (backward-compatible default).
    Only features explicitly set to False are considered disabled.
    """
    disabled = set()
    for feature_key, enabled in org_features.items():
        if enabled is False:
            disabled.update(FEATURE_PERMISSION_RESOURCES.get(feature_key, []))
    return disabled


def filter_permissions_by_features(permissions: dict, org_features: dict) -> dict:
    """Strip permission resources that belong to disabled org features."""
    if not org_features:
        return permissions
    disabled = get_disabled_resources(org_features)
    if not disabled:
        return permissions
    return {r: a for r, a in permissions.items() if r not in disabled}
