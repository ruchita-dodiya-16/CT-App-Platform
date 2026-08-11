"""Tests for core.constants updated structure."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from core.constants import (
    DEFAULT_ORG_ROLES,
    FEATURE_PERMISSION_RESOURCES,
    FEATURES,
    PERMISSION_CATEGORIES,
    filter_permissions_by_features,
    get_all_permission_keys,
    get_disabled_resources,
    validate_permission,
)


class TestDefaultOrgRoles:
    def test_has_expected_role_names(self):
        names = [r["name"] for r in DEFAULT_ORG_ROLES]
        for role in ("owner", "admin", "manager", "developer", "viewer", "guest"):
            assert role in names

    def test_owner_has_key_resources(self):
        owner = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "owner")
        for resource in ("caa", "pea", "taa", "triage", "integration", "audit"):
            assert resource in owner["permissions"]


class TestPermissionCategories:
    def test_has_agent_categories(self):
        for cat in ("caa", "pea", "taa", "triage", "project_analysis"):
            assert cat in PERMISSION_CATEGORIES

    def test_integration_ticket_exists(self):
        assert "integration:ticket" in PERMISSION_CATEGORIES
        assert "write" in PERMISSION_CATEGORIES["integration:ticket"]["permissions"]


class TestFeatures:
    def test_has_updated_keys(self):
        for key in ("repositories", "caa", "pea", "taa", "triage", "integration", "audit", "chat"):
            assert key in FEATURES

    def test_feature_has_tiers(self):
        for cfg in FEATURES.values():
            assert "tiers" in cfg
            assert isinstance(cfg["tiers"], list)


class TestFeaturePermissionResources:
    def test_integration_maps_multiple(self):
        res = FEATURE_PERMISSION_RESOURCES["integration"]
        assert "integration" in res
        assert "integration:ticket" in res

    def test_all_feature_keys_present(self):
        for key in FEATURES:
            assert key in FEATURE_PERMISSION_RESOURCES


class TestGetDisabledResources:
    def test_empty_features_means_none_disabled(self):
        assert get_disabled_resources({}) == set()

    def test_disabled_integration(self):
        disabled = get_disabled_resources({"integration": False})
        assert "integration" in disabled
        assert "integration:ticket" in disabled

    def test_enabled_feature_not_disabled(self):
        disabled = get_disabled_resources({"caa": True, "pea": False})
        assert "caa" not in disabled
        assert "pea" in disabled


class TestFilterPermissionsByFeatures:
    def test_no_features_returns_all(self):
        perms = {"caa": ["read"], "pea": ["run"]}
        assert filter_permissions_by_features(perms, {}) == perms

    def test_strips_disabled(self):
        perms = {"caa": ["read"], "pea": ["run"], "taa": ["read"]}
        result = filter_permissions_by_features(perms, {"pea": False})
        assert "pea" not in result
        assert "caa" in result
        assert "taa" in result


class TestHelpers:
    def test_get_all_permission_keys(self):
        keys = get_all_permission_keys()
        assert "organization:read" in keys
        assert "caa:run" in keys

    def test_validate_permission_valid(self):
        assert validate_permission("caa", "run") is True

    def test_validate_permission_invalid_category(self):
        assert validate_permission("nonexistent", "read") is False

    def test_validate_permission_invalid_action(self):
        assert validate_permission("caa", "destroy") is False
