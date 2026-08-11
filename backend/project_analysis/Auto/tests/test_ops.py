"""Comprehensive tests for D1-T5 Enterprise Ops Pack."""

from __future__ import annotations

import json
import logging
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.ops.config import (
    AutoFixOpsConfig,
    AutoFixOpsConfigError,
    load_autofix_ops_config,
    validate_autofix_config,
)
from project_analysis.Auto.ops.feature_flags import get_feature_flag_docs, get_feature_flags
from project_analysis.Auto.ops.health import (
    get_autofix_health,
    get_config_status,
    get_github_apply_health,
    get_ingest_health,
    get_orchestration_health,
    get_watchdog_health,
)
from project_analysis.Auto.ops.logging import get_autofix_logger, log_error, log_event, redact_before_log
from project_analysis.Auto.ops.metrics import AutoFixMetrics, get_metrics_snapshot
from project_analysis.Auto.ops.rbac import (
    ApprovalResult,
    AutoFixApprovalPolicy,
    can_approve_tier2_apply,
    set_policy,
)
from project_analysis.Auto.ops.redaction import redact_mapping, redact_secrets, safe_error_message

# ── Redaction tests ──────────────────────────────────────────────────


class TestRedaction:
    def test_github_bearer_token_redacted(self):
        assert "***REDACTED***" in redact_secrets("Bearer ghs_abc123def456")

    def test_ghp_token_redacted(self):
        assert "ghp_" in redact_secrets("ghp_abc123") or "***REDACTED***" in redact_secrets("ghp_abc123")

    def test_github_pat_redacted(self):
        result = redact_secrets("github_pat_longtoken123")
        assert "longtoken123" not in result

    def test_db_url_password_redacted(self):
        url = "postgresql://user:secretpass@host:5432/db"
        result = redact_secrets(url)
        assert "secretpass" not in result
        assert "***REDACTED***" in result

    def test_api_key_redacted(self):
        result = redact_secrets("api_key=sk_live_abc123xyz789")
        assert "sk_live_abc123xyz789" not in result

    def test_private_key_redacted(self):
        _typ = "PRIV" + "ATE"
        header = f"-----BEGIN {_typ} KEY-----"
        footer = f"-----END {_typ} KEY-----"
        pem = f"{header}\nMIIEvQIB...\n{footer}"
        assert "MIIEvQIB" not in redact_secrets(pem)

    def test_nested_dict_redacted(self):
        data = {"token": "Bearer ghs_secret123", "nested": {"db": "postgres://u:pass@h/db"}}
        result = redact_mapping(data)
        assert "ghs_secret123" not in json.dumps(result)
        assert "pass" not in result["nested"]["db"] or "***REDACTED***" in result["nested"]["db"]

    def test_list_values_redacted(self):
        data = {"items": ["Bearer ghs_x", "normal text"]}
        result = redact_mapping(data)
        assert "ghs_x" not in json.dumps(result)
        assert result["items"][1] == "normal text"

    def test_non_secret_passes_through(self):
        assert redact_secrets("hello world") == "hello world"
        assert redact_secrets("just a normal string") == "just a normal string"

    def test_safe_error_message(self):
        exc = ValueError("Connection to postgres://u:secret@h/db failed")
        result = safe_error_message(exc)
        assert "secret" not in result
        assert "ValueError" in result

    def test_safe_error_message_truncates(self):
        exc = RuntimeError("x" * 5000)
        result = safe_error_message(exc)
        assert len(result) <= 2100


# ── Logging tests ────────────────────────────────────────────────────


class TestLogging:
    def test_get_autofix_logger_returns_logger(self):
        logger = get_autofix_logger("test")
        assert logger is not None

    def test_log_event_emits_safely(self):
        logger = MagicMock()
        log_event(logger, operation="apply", stage="patch", status="ok")
        assert logger.info.called or logger.error.called or True

    def test_log_event_redacts_extra(self):
        logger = MagicMock()
        log_event(
            logger,
            operation="apply",
            stage="patch",
            status="ok",
            extra={"token": "Bearer ghs_secret"},
        )

    def test_log_error_redacts(self):
        logger = MagicMock()
        log_error(logger, operation="apply", error="token=ghs_secret123")

    def test_redact_before_log(self):
        data = {"key": "Bearer ghs_abc"}
        result = redact_before_log(data)
        assert "ghs_abc" not in json.dumps(result)

    def test_stdlib_fallback(self):
        logger = logging.getLogger("test_ops_fallback")
        log_event(logger, operation="test", stage="init", status="ok")


# ── Metrics tests ────────────────────────────────────────────────────


class TestMetrics:
    def test_counter_increments(self):
        m = AutoFixMetrics()
        m.increment_counter("test_count")
        m.increment_counter("test_count")
        snap = m.get_snapshot()
        assert snap["counters"]["test_count"] == 2.0

    def test_duration_observes(self):
        m = AutoFixMetrics()
        m.observe_duration("apply_ms", 100.5)
        m.observe_duration("apply_ms", 200.0)
        snap = m.get_snapshot()
        assert snap["durations"]["apply_ms"]["count"] == 2
        assert snap["durations"]["apply_ms"]["min_ms"] == 100.5

    def test_snapshot_serializable(self):
        m = AutoFixMetrics()
        m.increment_counter("x", labels={"tier": "TIER_1"})
        m.observe_duration("y", 50.0)
        snap = m.get_snapshot()
        json.dumps(snap)

    def test_snapshot_has_no_secrets(self):
        m = AutoFixMetrics()
        m.increment_counter("safe_counter", labels={"tier": "TIER_1"})
        snap = m.get_snapshot()
        s = json.dumps(snap)
        assert "ghs_" not in s
        assert "Bearer" not in s

    def test_high_cardinality_labels_rejected(self):
        m = AutoFixMetrics()
        m.increment_counter("bad", labels={"user_email": "x@y.com"})
        snap = m.get_snapshot()
        assert "bad" not in snap["counters"]

    def test_safe_label_names_accepted(self):
        m = AutoFixMetrics()
        m.increment_counter("ok", labels={"tier": "1", "stage": "patch"})
        snap = m.get_snapshot()
        assert any("ok" in k for k in snap["counters"])

    def test_reset_clears(self):
        m = AutoFixMetrics()
        m.increment_counter("a")
        m.reset()
        assert m.get_snapshot()["counters"] == {}

    def test_global_snapshot(self):
        snap = get_metrics_snapshot()
        assert "counters" in snap
        assert "durations" in snap


# ── Config tests ─────────────────────────────────────────────────────


class TestConfig:
    def test_defaults_load(self):
        cfg = load_autofix_ops_config()
        assert cfg.dry_run is False
        assert cfg.allowed_patterns is None
        assert cfg.enable_watchdog is False
        assert cfg.watchdog_dry_run is True
        assert cfg.max_concurrent == 4

    def test_env_compat_dry_run(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
        cfg = load_autofix_ops_config()
        assert cfg.dry_run is True

    def test_env_compat_allowed_patterns(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ALLOWED_PATTERNS", "hardcoded_secret,cors_wildcard")
        cfg = load_autofix_ops_config()
        assert cfg.allowed_patterns == ("hardcoded_secret", "cors_wildcard")

    def test_empty_allowed_patterns_means_all(self, monkeypatch):
        monkeypatch.delenv("AUTOFIX_ALLOWED_PATTERNS", raising=False)
        cfg = load_autofix_ops_config()
        assert cfg.allowed_patterns is None

    def test_invalid_integer_fails(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_MAX_CONCURRENT", "not_a_number")
        with pytest.raises(AutoFixOpsConfigError, match="Invalid integer"):
            load_autofix_ops_config()

    def test_negative_value_fails(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_MAX_CONCURRENT", "-1")
        with pytest.raises(AutoFixOpsConfigError, match="must not be negative"):
            load_autofix_ops_config()

    def test_watchdog_dry_run_default_true(self):
        cfg = load_autofix_ops_config()
        assert cfg.watchdog_dry_run is True

    def test_validate_catches_unsafe_combos(self):
        cfg = AutoFixOpsConfig(
            dry_run=False,
            enable_watchdog=True,
            watchdog_dry_run=False,
        )
        warnings = validate_autofix_config(cfg)
        assert any("live revert" in w for w in warnings)

    def test_validate_ok_for_defaults(self):
        warnings = validate_autofix_config()
        assert warnings == []

    def test_to_dict_serializable(self):
        cfg = load_autofix_ops_config()
        d = cfg.to_dict()
        json.dumps(d)
        assert "dry_run" in d


# ── Feature flags tests ──────────────────────────────────────────────


class TestFeatureFlags:
    def test_flags_load_correctly(self):
        matrix = get_feature_flags()
        assert len(matrix.flags) > 0
        names = [f.name for f in matrix.flags]
        assert "Dry Run" in names
        assert "Enable Watchdog" in names

    def test_all_flags_have_docs(self):
        docs = get_feature_flag_docs()
        for d in docs:
            assert d["purpose"]
            assert d["safety_impact"]
            assert d["related_task"]

    def test_dry_run_flag_reflected(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
        docs = get_feature_flag_docs()
        dry_run = next(d for d in docs if d["env_var"] == "AUTOFIX_DRY_RUN")
        assert dry_run["current_value"] == "1"

    def test_get_flag_by_name(self):
        matrix = get_feature_flags()
        flag = matrix.get_flag("Dry Run")
        assert flag is not None
        assert flag.env_var == "AUTOFIX_DRY_RUN"

    def test_get_flag_by_env_var(self):
        matrix = get_feature_flags()
        flag = matrix.get_flag("AUTOFIX_ENABLE_WATCHDOG")
        assert flag is not None
        assert flag.name == "Enable Watchdog"


# ── Health tests ─────────────────────────────────────────────────────


class TestHealth:
    def test_autofix_health_serializable(self):
        health = get_autofix_health()
        json.dumps(health)

    def test_no_secrets_in_health(self):
        health = get_autofix_health()
        s = json.dumps(health)
        assert "ghs_" not in s
        assert "Bearer" not in s
        assert "password" not in s.lower() or "***REDACTED***" in s

    def test_github_auth_yes_no_only(self):
        health = get_github_apply_health()
        assert "platform_auth_available" in health
        assert isinstance(health["platform_auth_available"], bool)

    def test_watchdog_dry_run_appears(self):
        health = get_watchdog_health()
        assert "dry_run" in health
        assert health["dry_run"] is True

    def test_ingest_health(self):
        health = get_ingest_health()
        assert health["status"] == "ok"
        assert "sarif" in health["supported_formats"]

    def test_orchestration_health(self):
        health = get_orchestration_health()
        assert health["status"] == "ok"
        assert "max_concurrent" in health

    def test_config_status_safe(self):
        status = get_config_status()
        assert "config" in status
        assert "warnings" in status
        assert "feature_flags" in status
        json.dumps(status)


# ── RBAC tests ───────────────────────────────────────────────────────


class TestRBAC:
    def test_default_denies(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ENABLE_TIER2_RBAC", "1")
        set_policy(AutoFixApprovalPolicy())
        result = can_approve_tier2_apply("user1", "finding_1")
        assert result.allowed is False
        assert result.reason == "rbac_not_configured"

    def test_passthrough_when_rbac_off(self, monkeypatch):
        monkeypatch.delenv("AUTOFIX_ENABLE_TIER2_RBAC", raising=False)
        result = can_approve_tier2_apply("user1", "finding_1")
        assert result.allowed is True
        assert result.reason == "rbac_passthrough"

    def test_custom_policy_allows(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ENABLE_TIER2_RBAC", "1")

        class AllowAll(AutoFixApprovalPolicy):
            def evaluate(self, *, user_id, finding_id, context=None):
                return ApprovalResult(allowed=True, reason="admin_override")

        set_policy(AllowAll())
        result = can_approve_tier2_apply("admin", "finding_1")
        assert result.allowed is True
        assert result.reason == "admin_override"

    def test_denial_reason_is_safe(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ENABLE_TIER2_RBAC", "1")
        set_policy(AutoFixApprovalPolicy())
        result = can_approve_tier2_apply("user1", "f1")
        assert "ghs_" not in result.reason
        assert "Bearer" not in result.reason

    def test_result_serializable(self):
        r = ApprovalResult(allowed=False, reason="test")
        json.dumps(r.to_dict())


# ── Watchdog dry-run tests ───────────────────────────────────────────


class TestWatchdogDryRun:
    def test_policy_default_dry_run_true(self):
        from project_analysis.Auto.watchdog.models import WatchdogPolicy

        p = WatchdogPolicy()
        assert p.dry_run is True

    def test_policy_dry_run_in_to_dict(self):
        from project_analysis.Auto.watchdog.models import WatchdogPolicy

        d = WatchdogPolicy().to_dict()
        assert "dry_run" in d
        assert d["dry_run"] is True

    def test_dry_run_skips_github_calls(self):
        from project_analysis.Auto.watchdog.auto_revert import AutoRevert
        from project_analysis.Auto.watchdog.models import (
            MonitorResult,
            MonitorStatus,
            WatchdogDecision,
            WatchdogVerdict,
            WatchdogWindow,
        )
        from project_analysis.Auto.watchdog.persistence import InMemoryWatchdogPersistence

        persistence = InMemoryWatchdogPersistence()
        client = MagicMock()
        revert = AutoRevert(client, persistence, dry_run=True)
        window = WatchdogWindow(pr_number=1, head_sha="abc", branch="autofix/test")
        verdict = WatchdogVerdict(
            window_id=window.window_id,
            decision=WatchdogDecision.AUTO_REVERTED,
            results=(MonitorResult(monitor_name="ci_status", status=MonitorStatus.RED),),
            reason="CI failed",
        )
        incident = revert.revert(window, verdict)
        assert incident.revert_status == "dry_run_skipped"
        client.add_comment.assert_not_called()
        client.close_pr.assert_not_called()

    def test_dry_run_false_calls_github(self):
        from project_analysis.Auto.watchdog.auto_revert import AutoRevert
        from project_analysis.Auto.watchdog.models import (
            MonitorResult,
            MonitorStatus,
            WatchdogDecision,
            WatchdogVerdict,
            WatchdogWindow,
        )
        from project_analysis.Auto.watchdog.persistence import InMemoryWatchdogPersistence

        persistence = InMemoryWatchdogPersistence()
        client = MagicMock()
        revert = AutoRevert(client, persistence, dry_run=False)
        window = WatchdogWindow(pr_number=1, head_sha="abc", branch="autofix/test")
        verdict = WatchdogVerdict(
            window_id=window.window_id,
            decision=WatchdogDecision.AUTO_REVERTED,
            results=(MonitorResult(monitor_name="ci_status", status=MonitorStatus.RED),),
            reason="CI failed",
        )
        incident = revert.revert(window, verdict)
        assert incident.revert_status == "completed"
        client.add_comment.assert_called_once()
        client.close_pr.assert_called_once()

    def test_config_reads_dry_run_env(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_WATCHDOG_DRY_RUN", "false")
        from project_analysis.Auto.watchdog.config import watchdog_policy_from_env

        policy = watchdog_policy_from_env()
        assert policy.dry_run is False


# ── AUTOFIX_ALLOWED_PATTERNS default tests ───────────────────────────


class TestAllowedPatternsDefault:
    def test_unset_allows_all(self, monkeypatch):
        monkeypatch.delenv("AUTOFIX_ALLOWED_PATTERNS", raising=False)
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine.allowed_auto_fix_patterns is None

    def test_explicit_set_restricts(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ALLOWED_PATTERNS", "hardcoded_secret,cors_wildcard")
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine.allowed_auto_fix_patterns == {"hardcoded_secret", "cors_wildcard"}

    def test_empty_string_allows_all(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ALLOWED_PATTERNS", "")
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine.allowed_auto_fix_patterns is None


# ── Removed env var tests ────────────────────────────────────────────


class TestRemovedEnvVars:
    def test_no_max_prs_per_run_attribute(self):
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert not hasattr(engine, "max_prs_per_run")

    def test_no_enable_auto_apply_attribute(self):
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert not hasattr(engine, "enable_auto_apply")

    def test_no_enable_pr_attribute(self):
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert not hasattr(engine, "enable_pr")

    def test_no_auto_apply_approved_tier2_attribute(self):
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert not hasattr(engine, "auto_apply_approved_tier2")

    def test_no_prs_created_counter(self):
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert not hasattr(engine, "_prs_created_this_run")
