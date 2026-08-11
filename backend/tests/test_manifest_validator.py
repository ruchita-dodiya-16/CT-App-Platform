"""Tests for plugins.manifest_validator module."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from plugins.manifest_validator import (
    ManifestValidationError,
    PluginManifest,
    load_and_validate,
)

PLUGINS_ROOT = Path(__file__).resolve().parent.parent / "plugins"

VALID_MANIFEST = {
    "plugin_id": "test_plugin",
    "display_name": "Test Plugin",
    "category": "chat",
    "capabilities": ["oauth"],
    "credential_type": "oauth",
    "connect_flow": {"type": "oauth"},
}


@pytest.fixture
def base_manifest():
    return VALID_MANIFEST.copy()


# ── PluginManifest model validation ──────────────────────────────────────


class TestPluginManifestValid:
    def test_minimal_manifest(self, base_manifest):
        m = PluginManifest.model_validate(base_manifest)
        assert m.plugin_id == "test_plugin"
        assert m.display_name == "Test Plugin"
        assert m.category == "chat"
        assert m.status == "available"

    def test_full_manifest(self):
        data = {
            "plugin_id": "full_plugin",
            "display_name": "Full Plugin",
            "description": "A plugin with every field set.",
            "category": "version_control",
            "icon_url": "/static/icons/full.svg",
            "color": "#1a2b3c",
            "icon_needs_light_bg": True,
            "order": 42,
            "status": "beta",
            "status_label": "New",
            "admin_required": True,
            "admin_note": "Needs workspace admin.",
            "capabilities": ["oauth", "webhooks", "fetch_repos"],
            "credential_type": "pat",
            "supports_refresh": True,
            "connect_flow": {
                "type": "form",
                "fields": [
                    {"key": "token", "label": "Token", "type": "password"},
                ],
            },
            "scopes_display": [
                {"scope": "repo", "description": "Full repo access"},
            ],
            "setup_sections": [
                {"type": "scopes"},
                {"type": "checklist", "steps": ["Step 1"]},
            ],
        }
        m = PluginManifest.model_validate(data)
        assert m.order == 42
        assert m.status == "beta"
        assert m.admin_required is True
        assert len(m.scopes_display) == 1
        assert len(m.setup_sections) == 2


class TestPluginIdValidation:
    @pytest.mark.parametrize(
        "bad_id",
        [
            "TestPlugin",
            "test-plugin",
            "test.plugin",
            "a",
            "x" * 51,
            "1plugin",
            "test plugin",
        ],
    )
    def test_invalid_plugin_id_patterns(self, base_manifest, bad_id):
        base_manifest["plugin_id"] = bad_id
        with pytest.raises(Exception):
            PluginManifest.model_validate(base_manifest)


class TestCategoryValidation:
    def test_invalid_category(self, base_manifest):
        base_manifest["category"] = "nonexistent"
        with pytest.raises(Exception, match="Invalid category"):
            PluginManifest.model_validate(base_manifest)

    @pytest.mark.parametrize(
        "cat",
        [
            "version_control",
            "ide",
            "chat",
            "ticket_orchestration",
            "knowledge_base",
            "deployment",
        ],
    )
    def test_all_valid_categories(self, base_manifest, cat):
        base_manifest["category"] = cat
        m = PluginManifest.model_validate(base_manifest)
        assert m.category == cat


class TestCapabilitiesValidation:
    def test_invalid_capability(self, base_manifest):
        base_manifest["capabilities"] = ["oauth", "teleport"]
        with pytest.raises(Exception, match="Invalid capabilities"):
            PluginManifest.model_validate(base_manifest)


class TestCredentialTypeValidation:
    def test_invalid_credential_type(self, base_manifest):
        base_manifest["credential_type"] = "magic_key"
        with pytest.raises(Exception, match="Invalid credential_type"):
            PluginManifest.model_validate(base_manifest)

    @pytest.mark.parametrize(
        "cred",
        [
            "oauth",
            "pat",
            "bot_token",
            "app_key",
            "api_key",
        ],
    )
    def test_all_valid_credential_types(self, base_manifest, cred):
        base_manifest["credential_type"] = cred
        m = PluginManifest.model_validate(base_manifest)
        assert m.credential_type == cred


class TestIconUrlValidation:
    def test_invalid_icon_url(self, base_manifest):
        base_manifest["icon_url"] = "ftp://icons/bad.svg"
        with pytest.raises(Exception, match="icon_url must start with"):
            PluginManifest.model_validate(base_manifest)

    @pytest.mark.parametrize(
        "url",
        [
            "/static/icons/good.svg",
            "http://example.com/icon.png",
            "https://cdn.example.com/icon.png",
        ],
    )
    def test_valid_icon_urls(self, base_manifest, url):
        base_manifest["icon_url"] = url
        m = PluginManifest.model_validate(base_manifest)
        assert m.icon_url == url


class TestColorValidation:
    @pytest.mark.parametrize(
        "bad_color",
        [
            "#FFF",
            "1a2b3c",
            "#GGGGGG",
            "#1234567",
        ],
    )
    def test_invalid_color(self, base_manifest, bad_color):
        base_manifest["color"] = bad_color
        with pytest.raises(Exception):
            PluginManifest.model_validate(base_manifest)

    def test_valid_color(self, base_manifest):
        base_manifest["color"] = "#abCDef"
        m = PluginManifest.model_validate(base_manifest)
        assert m.color == "#abCDef"


class TestConnectFlowValidation:
    def test_oauth_flow(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "oauth"}
        m = PluginManifest.model_validate(base_manifest)
        assert m.connect_flow["type"] == "oauth"

    def test_app_install_flow(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "app_install"}
        m = PluginManifest.model_validate(base_manifest)
        assert m.connect_flow["type"] == "app_install"

    def test_form_flow_valid(self, base_manifest):
        base_manifest["connect_flow"] = {
            "type": "form",
            "fields": [
                {"key": "url", "label": "URL", "type": "url"},
            ],
        }
        m = PluginManifest.model_validate(base_manifest)
        assert m.connect_flow["type"] == "form"

    def test_deployment_picker_flow_valid(self, base_manifest):
        base_manifest["connect_flow"] = {
            "type": "deployment_picker",
            "options": [
                {
                    "key": "cloud",
                    "label": "Cloud",
                    "flow": {"type": "oauth"},
                },
            ],
        }
        m = PluginManifest.model_validate(base_manifest)
        assert m.connect_flow["type"] == "deployment_picker"

    def test_none_flow(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "none"}
        m = PluginManifest.model_validate(base_manifest)
        assert m.connect_flow["type"] == "none"

    def test_form_flow_missing_fields(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "form"}
        with pytest.raises(Exception, match="requires.*field"):
            PluginManifest.model_validate(base_manifest)

    def test_form_flow_empty_fields(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "form", "fields": []}
        with pytest.raises(Exception, match="requires.*field"):
            PluginManifest.model_validate(base_manifest)

    def test_form_flow_field_missing_key(self, base_manifest):
        base_manifest["connect_flow"] = {
            "type": "form",
            "fields": [{"label": "Token", "type": "password"}],
        }
        with pytest.raises(Exception, match="'key'.*'label'.*'type'"):
            PluginManifest.model_validate(base_manifest)

    def test_deployment_picker_missing_options(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "deployment_picker"}
        with pytest.raises(Exception, match="requires.*option"):
            PluginManifest.model_validate(base_manifest)

    def test_deployment_picker_empty_options(self, base_manifest):
        base_manifest["connect_flow"] = {
            "type": "deployment_picker",
            "options": [],
        }
        with pytest.raises(Exception, match="requires.*option"):
            PluginManifest.model_validate(base_manifest)

    def test_deployment_picker_option_missing_key(self, base_manifest):
        base_manifest["connect_flow"] = {
            "type": "deployment_picker",
            "options": [{"label": "Cloud"}],
        }
        with pytest.raises(Exception, match="'key'.*'label'.*'flow'"):
            PluginManifest.model_validate(base_manifest)

    def test_invalid_flow_type(self, base_manifest):
        base_manifest["connect_flow"] = {"type": "magic"}
        with pytest.raises(Exception, match="invalid"):
            PluginManifest.model_validate(base_manifest)

    def test_oauth_connect_flow_with_admin_warning_is_valid(self):
        """oauth connect flows may optionally include admin_warning."""
        from plugins.manifest_validator import AdminWarning, OAuthConnectFlow

        flow = OAuthConnectFlow(
            type="oauth",
            admin_warning=AdminWarning(
                title="Two admins required",
                message="A platform admin and a workspace admin must both act.",
            ),
        )
        assert flow.admin_warning.title == "Two admins required"

    def test_oauth_connect_flow_without_admin_warning_is_also_valid(self):
        """admin_warning is optional — oauth flows without it are still valid."""
        from plugins.manifest_validator import OAuthConnectFlow

        flow = OAuthConnectFlow(type="oauth")
        assert flow.admin_warning is None


class TestSetupSections:
    @pytest.mark.parametrize(
        "section_type",
        [
            "scopes",
            "app_installations",
            "repositories",
            "chat_config",
            "checklist",
            "setup_guide",
            "custom_panel",
        ],
    )
    def test_valid_setup_section_types(self, base_manifest, section_type):
        base_manifest["setup_sections"] = [{"type": section_type}]
        m = PluginManifest.model_validate(base_manifest)
        assert m.setup_sections[0].type == section_type

    def test_invalid_setup_section_type(self, base_manifest):
        base_manifest["setup_sections"] = [{"type": "unknown_panel"}]
        with pytest.raises(Exception):
            PluginManifest.model_validate(base_manifest)


class TestStatusValidation:
    @pytest.mark.parametrize("status", ["available", "coming_soon", "beta"])
    def test_valid_statuses(self, base_manifest, status):
        base_manifest["status"] = status
        m = PluginManifest.model_validate(base_manifest)
        assert m.status == status

    def test_invalid_status(self, base_manifest):
        base_manifest["status"] = "invalid"
        with pytest.raises(Exception):
            PluginManifest.model_validate(base_manifest)


# ── load_and_validate() ─────────────────────────────────────────────────


class TestLoadAndValidate:
    def test_valid_manifest_file(self, tmp_path, base_manifest):
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps(base_manifest))
        m = load_and_validate(f)
        assert m.plugin_id == "test_plugin"

    def test_file_not_found(self, tmp_path):
        with pytest.raises(ManifestValidationError, match="not found"):
            load_and_validate(tmp_path / "missing.json")

    def test_invalid_json(self, tmp_path):
        f = tmp_path / "manifest.json"
        f.write_text("{not valid json!!}")
        with pytest.raises(ManifestValidationError, match="Invalid JSON"):
            load_and_validate(f)

    def test_json_not_a_dict(self, tmp_path):
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps([1, 2, 3]))
        with pytest.raises(ManifestValidationError, match="JSON object"):
            load_and_validate(f)

    def test_json_with_validation_errors(self, tmp_path):
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps({"plugin_id": "BAD"}))
        with pytest.raises(ManifestValidationError, match="validation failed"):
            load_and_validate(f)

    def test_strips_schema_key(self, tmp_path, base_manifest):
        base_manifest["$schema"] = "./manifest_schema.json"
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps(base_manifest))
        m = load_and_validate(f)
        assert m.plugin_id == "test_plugin"


class TestManifestValidationError:
    def test_is_exception(self):
        assert issubclass(ManifestValidationError, Exception)

    def test_carries_message(self):
        err = ManifestValidationError("something broke")
        assert str(err) == "something broke"


# ── All existing manifests pass validation ───────────────────────────────


class TestExistingManifests:
    @staticmethod
    def _discover_manifests():
        return sorted(PLUGINS_ROOT.glob("*/*/manifest.json"))

    def test_all_manifests_discovered(self):
        manifests = self._discover_manifests()
        assert len(manifests) >= 10, f"Expected at least 10 manifest files, found {len(manifests)}"

    @pytest.mark.parametrize(
        "manifest_path",
        sorted((Path(__file__).resolve().parent.parent / "plugins").glob("*/*/manifest.json")),
        ids=lambda p: f"{p.parent.parent.name}/{p.parent.name}",
    )
    def test_manifest_validates(self, manifest_path):
        result = load_and_validate(manifest_path)
        assert result.plugin_id
        assert result.display_name
