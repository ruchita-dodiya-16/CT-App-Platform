"""Integration tests for the manifest system,
plugin registry, and API surface.

Part 1: Registry discovers plugins, attaches manifests,
        and produces correct meta.
Part 2: Sanity-checks every manifest.json on disk.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from plugins.categories import CATEGORY_META
from plugins.manifest_validator import load_and_validate

PLUGINS_DIR = Path(__file__).resolve().parent.parent / "plugins"
ALL_MANIFESTS = sorted(PLUGINS_DIR.glob("*/*/manifest.json"))

EXPECTED_PLUGIN_IDS = {
    "github",
    "azure_devops",
    "slack",
    "jira",
    "linear",
    "confluence",
    "notion",
    "cursor",
    "claude_code",
    "antigravity",
}

VALID_FLOW_TYPES = {
    "oauth",
    "app_install",
    "form",
    "deployment_picker",
    "none",
}
VALID_STATUSES = {"available", "coming_soon", "beta"}

REQUIRED_META_KEYS = {
    "id",
    "name",
    "category",
    "capabilities",
    "credential_type",
    "order",
    "status",
    "connect_flow",
    "setup_sections",
    "scopes_display",
}

EXPECTED_CATEGORIES = {
    "version_control",
    "ide",
    "chat",
    "ticket_orchestration",
    "knowledge_base",
    "deployment",
}

CATEGORY_REQUIRED_KEYS = {"label", "icon", "order", "description"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _try_discover():
    """Attempt plugin discovery, tolerating import failures."""
    from plugins.registry import PluginRegistry

    PluginRegistry.clear()
    try:
        PluginRegistry.discover_and_register()
    except Exception:
        pass
    return PluginRegistry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def registry():
    """Discover and register all plugins once per module."""
    return _try_discover()


@pytest.fixture(scope="module")
def registered_plugins(registry):
    return registry.list_all()


@pytest.fixture(
    params=[str(m) for m in ALL_MANIFESTS],
    ids=[f"{m.parent.parent.name}/{m.parent.name}" for m in ALL_MANIFESTS],
)
def manifest_path(request):
    return Path(request.param)


@pytest.fixture()
def manifest_data(manifest_path):
    return json.loads(manifest_path.read_text(encoding="utf-8"))


@pytest.fixture()
def validated_manifest(manifest_path):
    return load_and_validate(manifest_path)


# ===================================================================
# Part 1 — Registry tests
# ===================================================================


class TestRegistryDiscovery:
    """Verify that discover_and_register populates the registry correctly."""

    def test_all_expected_plugins_registered(
        self,
        registry,
        registered_plugins,
    ):
        ids = {p.plugin_id for p in registered_plugins}
        missing = EXPECTED_PLUGIN_IDS - ids
        assert len(registered_plugins) >= 10, f"Expected >=10 plugins, got {len(registered_plugins)}"
        assert not missing, f"Missing plugins: {missing}"

    def test_manifest_attached_when_present(
        self,
        registered_plugins,
    ):
        for plugin in registered_plugins:
            cat = plugin.category.value
            pid = plugin.plugin_id
            mf = PLUGINS_DIR / cat / pid / "manifest.json"
            if mf.is_file():
                assert getattr(plugin, "_manifest", None) is not None, (
                    f"Plugin {pid} has manifest.json but _manifest is None"
                )

    def test_manifest_id_matches_class_id(
        self,
        registered_plugins,
    ):
        for plugin in registered_plugins:
            m = getattr(plugin, "_manifest", None)
            if m is None:
                continue
            assert m.plugin_id == plugin.plugin_id, f"Manifest ID '{m.plugin_id}' != class ID '{plugin.plugin_id}'"

    def test_meta_includes_manifest_fields(
        self,
        registered_plugins,
    ):
        for plugin in registered_plugins:
            if getattr(plugin, "_manifest", None) is None:
                continue
            meta = plugin.meta
            missing = REQUIRED_META_KEYS - meta.keys()
            assert not missing, f"Plugin {plugin.plugin_id} meta missing keys: {missing}"


class TestCategoryMeta:
    """CATEGORY_META covers all expected categories."""

    def test_expected_categories_present(self):
        missing = EXPECTED_CATEGORIES - CATEGORY_META.keys()
        assert not missing, f"CATEGORY_META missing: {missing}"

    @pytest.mark.parametrize(
        "cat",
        sorted(EXPECTED_CATEGORIES),
    )
    def test_category_has_required_keys(self, cat):
        entry = CATEGORY_META[cat]
        missing = CATEGORY_REQUIRED_KEYS - entry.keys()
        assert not missing, f"Category '{cat}' missing: {missing}"


# ===================================================================
# Part 2 — Manifest content sanity
# ===================================================================


class TestManifestRequiredFields:
    """Every manifest.json must have the core required fields."""

    REQUIRED_FIELDS = {
        "plugin_id",
        "display_name",
        "category",
        "capabilities",
        "credential_type",
        "connect_flow",
    }

    def test_required_fields_present(
        self,
        manifest_path,
        manifest_data,
    ):
        missing = self.REQUIRED_FIELDS - manifest_data.keys()
        rel = manifest_path.relative_to(PLUGINS_DIR)
        assert not missing, f"{rel} missing fields: {missing}"


class TestManifestConnectFlow:
    def test_flow_type_valid(
        self,
        manifest_data,
        manifest_path,
    ):
        flow = manifest_data.get("connect_flow", {})
        flow_type = flow.get("type")
        assert flow_type in VALID_FLOW_TYPES, (
            f"{manifest_path.name}: connect_flow.type '{flow_type}' not in {VALID_FLOW_TYPES}"
        )


class TestManifestSetupGuideSteps:
    def test_setup_guide_has_steps(
        self,
        manifest_data,
        manifest_path,
    ):
        sections = manifest_data.get("setup_sections", [])
        for section in sections:
            if section.get("type") != "setup_guide":
                continue
            steps = section.get("steps", [])
            rel = manifest_path.relative_to(PLUGINS_DIR)
            assert steps and len(steps) > 0, f"{rel}: setup_guide has empty steps"


class TestManifestUniqueIds:
    def test_no_duplicate_plugin_ids(self):
        seen: dict[str, Path] = {}
        for mpath in ALL_MANIFESTS:
            raw = mpath.read_text(encoding="utf-8")
            data = json.loads(raw)
            pid = data.get("plugin_id")
            if pid in seen:
                a = seen[pid].relative_to(PLUGINS_DIR)
                b = mpath.relative_to(PLUGINS_DIR)
                pytest.fail(f"Duplicate plugin_id '{pid}': {a} and {b}")
            seen[pid] = mpath


class TestManifestOrderField:
    def test_order_is_non_negative_int(
        self,
        manifest_data,
        manifest_path,
    ):
        order = manifest_data.get("order", 0)
        rel = manifest_path.relative_to(PLUGINS_DIR)
        assert isinstance(order, int) and order >= 0, f"{rel}: order must be non-negative int, got {order!r}"


class TestManifestStatusField:
    def test_status_is_valid(
        self,
        manifest_data,
        manifest_path,
    ):
        status = manifest_data.get("status", "available")
        rel = manifest_path.relative_to(PLUGINS_DIR)
        assert status in VALID_STATUSES, f"{rel}: status '{status}' not in {VALID_STATUSES}"


class TestManifestValidation:
    """load_and_validate succeeds for every shipped manifest."""

    def test_validates_cleanly(self, validated_manifest):
        assert validated_manifest is not None
        assert validated_manifest.plugin_id

    def test_total_manifest_count(self):
        assert len(ALL_MANIFESTS) >= 10, f"Expected >=10 manifests, found {len(ALL_MANIFESTS)}"
