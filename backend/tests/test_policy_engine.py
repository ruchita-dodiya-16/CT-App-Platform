"""Unit tests for services.governance.policy_engine.PolicyEngine — mocks DB session."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import pytest

from api.v1.schemas.governance import HookVerdict
from services.governance.policy_engine import PolicyEngine, PolicyViolation


def _make_policy(
    id: int,
    name: str = "Test Policy",
    mode: str = "monitor",
    rules=None,
):
    pol = MagicMock()
    pol.id = id
    pol.name = name
    pol.mode = mode
    pol.rules = rules or []
    return pol


def _analyze(policies, payload, event_type="hook", user_id=None):
    db = MagicMock()
    db.add = MagicMock()
    db.commit = MagicMock()
    db.refresh = MagicMock()

    with patch(
        "services.governance.policy_engine.Mgr.get_policies",
        return_value=policies,
    ):
        return PolicyEngine.analyze(
            db=db,
            org_id=1,
            event_type=event_type,
            payload=payload,
            user_id=user_id,
        )


class TestPolicyEngineAnalyze:
    def test_no_policies_returns_allow(self):
        verdict, violations, trace_id = _analyze([], {"command": "git status"})
        assert verdict == HookVerdict.ALLOW
        assert violations == []

    def test_no_matching_rules_returns_allow(self):
        pol = _make_policy(1, rules=[{"pattern": "rm -rf", "target": "command"}])
        verdict, violations, _ = _analyze([pol], {"command": "git status"})
        assert verdict == HookVerdict.ALLOW
        assert violations == []

    def test_monitor_match_returns_warn(self):
        pol = _make_policy(
            1,
            mode="monitor",
            rules=[{"pattern": "rm", "target": "command", "severity": "high"}],
        )
        verdict, violations, _ = _analyze([pol], {"command": "rm /tmp/file"})
        assert verdict == HookVerdict.WARN
        assert len(violations) == 1
        assert violations[0].policy_id == 1

    def test_enforce_match_returns_block(self):
        pol = _make_policy(
            1,
            mode="enforce",
            rules=[{"pattern": "delete", "target": "command", "severity": "critical"}],
        )
        verdict, violations, _ = _analyze([pol], {"command": "delete all data"})
        assert verdict == HookVerdict.BLOCK
        assert len(violations) == 1

    def test_enforce_violation_overrides_monitor(self):
        monitor_pol = _make_policy(
            1,
            mode="monitor",
            rules=[{"pattern": "test", "target": "command"}],
        )
        enforce_pol = _make_policy(
            2,
            mode="enforce",
            rules=[{"pattern": "test", "target": "command"}],
        )
        verdict, violations, _ = _analyze([monitor_pol, enforce_pol], {"command": "run test"})
        assert verdict == HookVerdict.BLOCK
        # Only enforce violations kept when both match
        assert all(v.policy_id == 2 for v in violations)

    def test_invalid_regex_is_skipped(self):
        pol = _make_policy(
            1,
            rules=[{"pattern": "[invalid(regex", "target": "command"}],
        )
        verdict, violations, _ = _analyze([pol], {"command": "any command"})
        assert verdict == HookVerdict.ALLOW
        assert violations == []

    def test_missing_target_field_is_skipped(self):
        pol = _make_policy(
            1,
            rules=[{"pattern": "secret", "target": "nonexistent_field"}],
        )
        verdict, violations, _ = _analyze([pol], {"command": "git push"})
        assert verdict == HookVerdict.ALLOW

    def test_rules_as_dict_is_normalized_to_list(self):
        pol = _make_policy(
            1,
            rules={"pattern": "rm", "target": "command"},
        )
        verdict, violations, _ = _analyze([pol], {"command": "rm file"})
        assert verdict == HookVerdict.WARN

    def test_rule_without_pattern_is_skipped(self):
        pol = _make_policy(1, rules=[{"target": "command"}])
        verdict, violations, _ = _analyze([pol], {"command": "whatever"})
        assert verdict == HookVerdict.ALLOW

    def test_non_dict_rule_is_skipped(self):
        pol = _make_policy(1, rules=["not a dict", None, 42])
        verdict, violations, _ = _analyze([pol], {"command": "test"})
        assert verdict == HookVerdict.ALLOW

    def test_trace_is_created(self):
        db = MagicMock()
        with patch("services.governance.policy_engine.Mgr.get_policies", return_value=[]):
            PolicyEngine.analyze(db=db, org_id=5, event_type="hook", payload={"command": "ls"}, user_id=7)
        db.add.assert_called_once()
        db.commit.assert_called_once()

    def test_case_insensitive_matching(self):
        pol = _make_policy(1, rules=[{"pattern": "SECRET", "target": "command"}])
        verdict, violations, _ = _analyze([pol], {"command": "export secret=abc"})
        assert verdict == HookVerdict.WARN

    def test_violation_uses_default_message(self):
        pol = _make_policy(
            1,
            rules=[{"pattern": "rm", "target": "command"}],
        )
        _, violations, _ = _analyze([pol], {"command": "rm -rf ."})
        assert violations[0].message == "Policy rule matched"

    def test_custom_severity_and_message(self):
        pol = _make_policy(
            1,
            rules=[
                {
                    "pattern": "sudo",
                    "target": "command",
                    "severity": "critical",
                    "message": "sudo not allowed",
                }
            ],
        )
        _, violations, _ = _analyze([pol], {"command": "sudo apt-get install"})
        assert violations[0].severity == "critical"
        assert violations[0].message == "sudo not allowed"


class TestPolicyViolationDataclass:
    def test_fields_are_set(self):
        v = PolicyViolation(
            policy_id=1,
            policy_name="Test",
            rule="rm",
            severity="high",
            message="Dangerous command",
        )
        assert v.policy_id == 1
        assert v.policy_name == "Test"
        assert v.rule == "rm"
        assert v.severity == "high"
        assert v.message == "Dangerous command"
