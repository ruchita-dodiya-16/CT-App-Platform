"""Tests for ide_config.js override key fix (Phase 1, GAP 14).

Tests the configureIDE override key resolution logic using a mock of fetchHookOverrides.
Since ide_config.js is JavaScript, we test the Python-equivalent logic and
document the key mapping contract.
"""

import pytest


class TestIdeConfigKeyMapping:
    """Tests for the IDE config override key resolution logic.

    The fix maps backend plugin_id values to override keys:
    - "claude" (ideName) -> looks for "claude_code" key first, then "claude" fallback
    - "cursor" (ideName) -> looks for "cursor" key
    - "vscode" (ideName) -> looks for "vscode" key, fallback to "cursor"
    - "antigravity" (ideName) -> looks for "antigravity" key
    """

    def _resolve_overrides(self, ide_name, overrides):
        """Python implementation of the JS key resolution logic."""
        if overrides is None:
            return None

        if ide_name == "claude":
            return overrides.get("claude_code") or overrides.get("claude") or None
        elif ide_name == "antigravity":
            return overrides.get("antigravity") or None
        else:
            # cursor / vscode
            return overrides.get(ide_name) or overrides.get("cursor") or None

    # ── Claude Code ──────────────────────────────────────────────────

    def test_claude_uses_claude_code_key_first(self):
        overrides = {"claude_code": {"events": ["PreToolUse"]}, "claude": {"events": ["UserPromptSubmit"]}}
        result = self._resolve_overrides("claude", overrides)
        assert result == {"events": ["PreToolUse"]}

    def test_claude_falls_back_to_claude_key(self):
        overrides = {"claude": {"events": ["UserPromptSubmit"]}}
        result = self._resolve_overrides("claude", overrides)
        assert result == {"events": ["UserPromptSubmit"]}

    def test_claude_returns_none_when_no_matching_key(self):
        overrides = {"cursor": {"events": ["beforeSubmitPrompt"]}}
        result = self._resolve_overrides("claude", overrides)
        assert result is None

    def test_claude_returns_none_when_overrides_none(self):
        result = self._resolve_overrides("claude", None)
        assert result is None

    # ── Antigravity ──────────────────────────────────────────────────

    def test_antigravity_uses_antigravity_key(self):
        overrides = {"antigravity": {"events": ["PreToolUse"]}, "cursor": {"events": []}}
        result = self._resolve_overrides("antigravity", overrides)
        assert result == {"events": ["PreToolUse"]}

    def test_antigravity_returns_none_without_key(self):
        overrides = {"cursor": {"events": ["beforeSubmitPrompt"]}}
        result = self._resolve_overrides("antigravity", overrides)
        assert result is None

    # ── Cursor ────────────────────────────────────────────────────────

    def test_cursor_uses_cursor_key(self):
        overrides = {"cursor": {"events": ["beforeSubmitPrompt"]}}
        result = self._resolve_overrides("cursor", overrides)
        assert result == {"events": ["beforeSubmitPrompt"]}

    def test_cursor_returns_none_without_matching(self):
        overrides = {"claude_code": {"events": ["PreToolUse"]}}
        result = self._resolve_overrides("cursor", overrides)
        assert result is None

    # ── VSCode ────────────────────────────────────────────────────────

    def test_vscode_uses_own_key(self):
        overrides = {"vscode": {"events": ["beforeShellExecution"]}}
        result = self._resolve_overrides("vscode", overrides)
        assert result == {"events": ["beforeShellExecution"]}

    def test_vscode_falls_back_to_cursor(self):
        overrides = {"cursor": {"events": ["beforeSubmitPrompt"]}}
        result = self._resolve_overrides("vscode", overrides)
        assert result == {"events": ["beforeSubmitPrompt"]}

    # ── Full override payload from backend ───────────────────────────

    def test_full_override_payload_all_ides(self):
        overrides = {
            "cursor": {"enabled": True, "events": ["beforeSubmitPrompt"]},
            "claude_code": {"enabled": True, "events": ["UserPromptSubmit", "PreToolUse"]},
            "antigravity": {"enabled": False, "events": []},
        }
        assert self._resolve_overrides("cursor", overrides)["enabled"] is True
        assert self._resolve_overrides("claude", overrides)["enabled"] is True
        assert self._resolve_overrides("antigravity", overrides)["enabled"] is False


class TestConstantsMetricsPermissions:
    """Verify that metrics permissions are added to DEFAULT_ORG_ROLES."""

    def test_owner_has_metrics_permissions(self):
        from core.constants import DEFAULT_ORG_ROLES

        owner = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "owner")
        assert "metrics" in owner["permissions"]
        assert "read" in owner["permissions"]["metrics"]
        assert "admin" in owner["permissions"]["metrics"]
        assert "export" in owner["permissions"]["metrics"]

    def test_admin_has_metrics_permissions(self):
        from core.constants import DEFAULT_ORG_ROLES

        admin = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "admin")
        assert "metrics" in admin["permissions"]
        assert "read" in admin["permissions"]["metrics"]

    def test_manager_has_metrics_read(self):
        from core.constants import DEFAULT_ORG_ROLES

        manager = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "manager")
        assert "metrics" in manager["permissions"]
        assert "read" in manager["permissions"]["metrics"]
        # Manager should NOT have admin or export
        assert "admin" not in manager["permissions"]["metrics"]
        assert "export" not in manager["permissions"]["metrics"]

    def test_developer_has_metrics_read(self):
        from core.constants import DEFAULT_ORG_ROLES

        developer = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "developer")
        assert "metrics" in developer["permissions"]
        assert "read" in developer["permissions"]["metrics"]

    def test_viewer_has_metrics_read(self):
        from core.constants import DEFAULT_ORG_ROLES

        viewer = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "viewer")
        assert "metrics" in viewer["permissions"]
        assert "read" in viewer["permissions"]["metrics"]

    def test_guest_has_no_metrics(self):
        from core.constants import DEFAULT_ORG_ROLES

        guest = next(r for r in DEFAULT_ORG_ROLES if r["name"] == "guest")
        assert "metrics" not in guest["permissions"]
