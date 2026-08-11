"""Tests for core.rbac_permissions."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.rbac_permissions import (
    DEFAULT_ORG_ROLES,
    PERMISSION_CATEGORIES,
    SYSTEM_PERMISSION_GROUPS,
    get_all_permission_keys,
    get_role_permissions,
    resolve_permissions,
    validate_permission,
)


class TestPermissionCategories:
    def test_has_core_categories(self):
        for key in (
            "organization",
            "members",
            "roles",
            "projects",
            "repositories",
            "governance",
            "plugins",
            "ide",
            "settings",
            "billing",
            "sso",
            "audit",
            "api_keys",
        ):
            assert key in PERMISSION_CATEGORIES

    def test_has_document_categories(self):
        assert "documents" in PERMISSION_CATEGORIES
        assert "documents:project" in PERMISSION_CATEGORIES
        assert set(PERMISSION_CATEGORIES["documents"]["permissions"]) == {"read", "write", "delete"}
        assert set(PERMISSION_CATEGORIES["documents:project"]["permissions"]) == {"read", "write", "delete"}

    def test_has_rate_limits_category(self):
        assert "rate_limits" in PERMISSION_CATEGORIES
        assert set(PERMISSION_CATEGORIES["rate_limits"]["permissions"]) == {"read", "write"}

    def test_no_stale_agent_categories(self):
        for stale in ("caa", "pea", "taa", "triage", "project_analysis"):
            assert stale not in PERMISSION_CATEGORIES

    def test_plugin_subcategories(self):
        assert "plugins:webhooks" in PERMISSION_CATEGORIES
        assert "plugins:notifications" in PERMISSION_CATEGORIES
        assert "plugins:tickets" in PERMISSION_CATEGORIES


class TestSystemPermissionGroups:
    def test_count(self):
        assert len(SYSTEM_PERMISSION_GROUPS) == 8

    def test_document_manager_group(self):
        dm = SYSTEM_PERMISSION_GROUPS.get("document_manager")
        assert dm is not None
        assert dm["is_system"] is True
        resources = {p[0] for p in dm["permissions"]}
        assert "documents" in resources
        assert "documents:project" in resources

    def test_all_system(self):
        for name, group in SYSTEM_PERMISSION_GROUPS.items():
            assert group["is_system"] is True

    def test_permissions_are_valid(self):
        for name, group in SYSTEM_PERMISSION_GROUPS.items():
            for perm in group["permissions"]:
                assert validate_permission(perm[0], perm[1]), f"Invalid perm {perm} in {name}"


class TestDefaultOrgRoles:
    def test_role_names(self):
        names = {r["name"] for r in DEFAULT_ORG_ROLES}
        assert names == {"owner", "admin", "manager", "developer", "viewer", "guest"}

    def test_no_empty_permissions(self):
        """Every role should have at least one permission resource."""
        for role in DEFAULT_ORG_ROLES:
            assert len(role["permissions"]) > 0, f"Role '{role['name']}' has no permissions"

    def test_owner_has_all(self):
        owner = get_role_permissions("owner")
        for cat, cfg in PERMISSION_CATEGORIES.items():
            if cat in owner:
                assert set(cfg["permissions"]).issubset(set(owner[cat]))

    def test_owner_has_documents(self):
        owner = get_role_permissions("owner")
        assert "documents" in owner
        assert set(owner["documents"]) == {"read", "write", "delete"}
        assert "documents:project" in owner
        assert "rate_limits" in owner

    def test_developer_has_read_documents(self):
        dev = get_role_permissions("developer")
        assert "documents" in dev
        assert "read" in dev["documents"]
        assert "write" not in dev.get("documents", [])

    def test_viewer_has_read_documents(self):
        viewer = get_role_permissions("viewer")
        assert "documents" in viewer
        assert viewer["documents"] == ["read"]

    def test_guest_no_documents(self):
        guest = get_role_permissions("guest")
        assert "documents" not in guest


class TestHelpers:
    def test_get_all_keys(self):
        keys = get_all_permission_keys()
        assert "organization:read" in keys
        assert "plugins:webhooks:receive" in keys
        assert len(keys) > 30

    def test_validate_valid(self):
        assert validate_permission("organization", "read")

    def test_validate_invalid(self):
        assert not validate_permission("nonexistent", "read")
        assert not validate_permission("organization", "fly")

    def test_get_role_unknown(self):
        assert get_role_permissions("nonexistent") == {}

    def test_resolve_with_groups(self):
        base = {"organization": ["read"]}
        groups = [{"id": 1, "permissions": [["governance", "read"], ["governance", "analyze"]]}]
        merged = resolve_permissions(base, applied_group_ids=[1], custom_groups=groups)
        assert "governance" in merged
        assert "analyze" in merged["governance"]
        assert merged["organization"] == ["read"]

    def test_resolve_no_groups(self):
        base = {"organization": ["read"]}
        assert resolve_permissions(base) == base
