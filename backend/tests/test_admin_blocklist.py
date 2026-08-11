"""Tests for the admin blocklist (replaces PolicyEngine)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, PropertyMock, patch

import pytest

from services.governance.admin_blocklist import UNIVERSAL_BLOCKLIST, AdminBlocklist, BlocklistMatch


class FakeTrace:
    id = 99


class FakePolicy:
    config = {"admin_blocklist": []}


class TestUniversalBlocklist:
    def test_patterns_are_valid_regex(self):
        import re

        for pattern in UNIVERSAL_BLOCKLIST:
            re.compile(pattern)

    def test_rm_rf_root_blocked(self):
        matches = []
        import re

        for p in UNIVERSAL_BLOCKLIST:
            if re.search(p, "rm -rf / --no-preserve-root", re.IGNORECASE):
                matches.append(p)
        assert len(matches) >= 1

    def test_safe_command_not_blocked(self):
        import re

        for p in UNIVERSAL_BLOCKLIST:
            assert not re.search(p, "ls -la /home", re.IGNORECASE)


class TestAdminBlocklist:
    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.add = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock(side_effect=lambda t: setattr(t, "id", 99))
        return db

    @patch("services.governance.admin_blocklist.Mgr")
    def test_allow_safe_command(self, mock_mgr, mock_db):
        mock_mgr.get_governance_config.return_value = None
        verdict, matches, trace_id = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "git status"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.ALLOW
        assert len(matches) == 0

    @patch("services.governance.admin_blocklist.Mgr")
    def test_block_dangerous_command(self, mock_mgr, mock_db):
        mock_mgr.get_governance_config.return_value = None
        verdict, matches, trace_id = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "rm -rf /"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.BLOCK
        assert len(matches) >= 1

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist(self, mock_mgr, mock_db):
        fake_config = MagicMock()
        fake_config.config = {"admin_blocklist": [{"pattern": "kubectl delete", "message": "No k8s deletes"}]}
        mock_mgr.get_governance_config.return_value = fake_config
        verdict, matches, _ = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "kubectl delete pods --all"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.BLOCK
        assert any("k8s" in m.message for m in matches)

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist_string_entry(self, mock_mgr, mock_db):
        fake_config = MagicMock()
        fake_config.config = {"admin_blocklist": ["DROP TABLE"]}
        mock_mgr.get_governance_config.return_value = fake_config
        verdict, matches, _ = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "DROP TABLE users;"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.BLOCK

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist_non_string_entry_skipped(self, mock_mgr, mock_db):
        """An entry that is neither str nor dict should be skipped (continue branch)."""
        fake_config = MagicMock()
        fake_config.config = {"admin_blocklist": [42, None, "ls"]}
        mock_mgr.get_governance_config.return_value = fake_config
        verdict, matches, _ = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "ls"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.BLOCK
        assert len(matches) == 1

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist_empty_pattern_skipped(self, mock_mgr, mock_db):
        """A dict entry with an empty pattern should be skipped."""
        fake_config = MagicMock()
        fake_config.config = {"admin_blocklist": [{"pattern": "", "message": "no-op"}]}
        mock_mgr.get_governance_config.return_value = fake_config
        verdict, matches, _ = AdminBlocklist.check(
            db=mock_db,
            org_id=1,
            event_type="command",
            payload={"command": "git status"},
            user_id=1,
        )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.ALLOW

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist_unsafe_pattern_skipped(self, mock_mgr, mock_db):
        """A pattern with catastrophic backtracking detection should be skipped."""
        from services.governance.admin_blocklist import _is_safe_pattern

        # Catastrophic pattern is unsafe
        assert _is_safe_pattern("(a+)+b") is False
        # Too-long pattern
        assert _is_safe_pattern("x" * 501) is False
        # Invalid regex
        assert _is_safe_pattern("[invalid") is False

    @patch("services.governance.admin_blocklist.Mgr")
    def test_org_blocklist_invalid_regex_skipped(self, mock_mgr, mock_db):
        """An invalid regex in the blocklist should be skipped gracefully."""
        fake_config = MagicMock()
        # Use a pattern that passes _is_safe_pattern but fails re.search
        fake_config.config = {"admin_blocklist": [{"pattern": "valid", "message": "ok"}]}
        mock_mgr.get_governance_config.return_value = fake_config

        import re

        original_search = re.search

        def boom(pattern, text, flags=0):
            if pattern == "valid":
                raise re.error("simulated failure")
            return original_search(pattern, text, flags)

        with patch("services.governance.admin_blocklist.re.search", side_effect=boom):
            verdict, matches, _ = AdminBlocklist.check(
                db=mock_db,
                org_id=1,
                event_type="command",
                payload={"command": "git status"},
                user_id=1,
            )
        from api.v1.schemas.governance import HookVerdict

        assert verdict == HookVerdict.ALLOW
