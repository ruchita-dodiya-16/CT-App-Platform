"""
Tests covering several small/zero-coverage utility and task modules:
  - core/job_cache.py
  - utils/encryption.py
  - utils/security.py
  - services/governance/ide_config.py
  - services/governance/data_manager.py
  - services/governance/telemetry.py
  - tasks/integration_tasks.py
  - tasks/document_tasks.py
  - tasks/credential_tasks.py
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ===========================================================================
# core/job_cache.py
# ===========================================================================


class TestJobCache:
    def _make_redis(self, data=None):
        r = MagicMock()
        r.get.return_value = data
        return r

    def test_cache_job_status_stores_json(self):
        import json

        from core.job_cache import cache_job_status

        redis = self._make_redis()
        with patch("core.job_cache.get_redis", return_value=redis):
            cache_job_status(job_id=1, status="running", progress=50, message="halfway")
        assert redis.setex.called
        key, ttl, raw = redis.setex.call_args[0]
        assert key == "job_status:1"
        payload = json.loads(raw)
        assert payload["status"] == "running"
        assert payload["progress"] == 50

    def test_cache_job_status_swallows_redis_errors(self):
        from core.job_cache import cache_job_status

        with patch("core.job_cache.get_redis", side_effect=Exception("boom")):
            # Should not raise
            cache_job_status(job_id=99, status="ok", progress=100)

    def test_get_cached_job_status_returns_none_on_miss(self):
        from core.job_cache import get_cached_job_status

        redis = self._make_redis(data=None)
        with patch("core.job_cache.get_redis", return_value=redis):
            result = get_cached_job_status(job_id=42)
        assert result is None

    def test_get_cached_job_status_returns_parsed_dict(self):
        import json

        from core.job_cache import get_cached_job_status

        payload = json.dumps({"job_id": 7, "status": "done", "progress": 100})
        redis = self._make_redis(data=payload)
        with patch("core.job_cache.get_redis", return_value=redis):
            result = get_cached_job_status(job_id=7)
        assert result["status"] == "done"

    def test_get_cached_job_status_swallows_errors(self):
        from core.job_cache import get_cached_job_status

        with patch("core.job_cache.get_redis", side_effect=Exception("boom")):
            result = get_cached_job_status(job_id=1)
        assert result is None

    def test_invalidate_job_cache_deletes_key(self):
        from core.job_cache import invalidate_job_cache

        redis = MagicMock()
        with patch("core.job_cache.get_redis", return_value=redis):
            invalidate_job_cache(job_id=5)
        redis.delete.assert_called_once_with("job_status:5")

    def test_invalidate_job_cache_swallows_errors(self):
        from core.job_cache import invalidate_job_cache

        with patch("core.job_cache.get_redis", side_effect=Exception("boom")):
            invalidate_job_cache(job_id=1)  # no raise


# ===========================================================================
# utils/encryption.py
# ===========================================================================


class TestEncryption:
    def _make_fernet(self, encrypt_result=b"ENC", decrypt_result=b"DEC"):
        f = MagicMock()
        f.encrypt.return_value = encrypt_result
        f.decrypt.return_value = decrypt_result
        return f

    def test_encrypt_value_returns_empty_when_falsy(self):
        from utils.encryption import encrypt_value

        assert encrypt_value("") == ""

    def test_encrypt_value_warns_when_no_fernet(self):
        from utils.encryption import encrypt_value

        with patch("utils.encryption._fernet", None):
            result = encrypt_value("mytoken")
        assert result == "mytoken"

    def test_encrypt_value_encrypts_with_fernet(self):
        from utils.encryption import encrypt_value

        fernet = self._make_fernet(encrypt_result=b"CIPHERTEXT")
        with patch("utils.encryption._fernet", fernet):
            result = encrypt_value("plain")
        assert result == "CIPHERTEXT"

    def test_encrypt_value_raises_on_fernet_error(self):
        from utils.encryption import encrypt_value

        fernet = MagicMock()
        fernet.encrypt.side_effect = Exception("bad")
        with patch("utils.encryption._fernet", fernet):
            with pytest.raises(ValueError, match="Failed to encrypt"):
                encrypt_value("plain")

    def test_decrypt_value_returns_empty_when_falsy(self):
        from utils.encryption import decrypt_value

        assert decrypt_value("") == ""

    def test_decrypt_value_warns_when_no_fernet(self):
        from utils.encryption import decrypt_value

        with patch("utils.encryption._fernet", None):
            result = decrypt_value("encrypted")
        assert result == "encrypted"

    def test_decrypt_value_decrypts_with_fernet(self):
        from utils.encryption import decrypt_value

        fernet = self._make_fernet(decrypt_result=b"PLAINTEXT")
        with patch("utils.encryption._fernet", fernet):
            result = decrypt_value("ciphertext")
        assert result == "PLAINTEXT"

    def test_decrypt_value_raises_on_fernet_error(self):
        from utils.encryption import decrypt_value

        fernet = MagicMock()
        fernet.decrypt.side_effect = Exception("bad")
        with patch("utils.encryption._fernet", fernet):
            with pytest.raises(ValueError, match="Failed to decrypt"):
                decrypt_value("ciphertext")


# ===========================================================================
# utils/security.py
# ===========================================================================


class TestSecurity:
    def test_hash_and_verify_password(self):
        from utils.security import hash_password, verify_password

        hashed = hash_password("Test123!")
        assert verify_password("Test123!", hashed) is True
        assert verify_password("wrong", hashed) is False

    def test_generate_token_returns_string(self):
        from utils.security import generate_token

        tok = generate_token(16)
        assert isinstance(tok, str) and len(tok) > 0

    def test_generate_api_key_has_prefix(self):
        from utils.security import generate_api_key

        key = generate_api_key()
        assert key.startswith("ct_")


# ===========================================================================
# services/governance/ide_config.py
# ===========================================================================


class TestIDEConfigService:
    def test_generate_claude_config(self):
        from services.governance.ide_config import IDEConfigService

        cfg = IDEConfigService.generate_claude_config("/hook.sh", "https://api.example.com/")
        assert cfg["backend_url"] == "https://api.example.com"
        assert cfg["hook_script"] == "/hook.sh"

    def test_generate_cursor_mcp_config(self):
        from services.governance.ide_config import IDEConfigService

        cfg = IDEConfigService.generate_cursor_mcp_config("/mcp.py", "https://api.example.com")
        assert "cognitivtrust" in cfg["mcpServers"]

    def test_generate_antigravity_config(self):
        from services.governance.ide_config import IDEConfigService

        cfg = IDEConfigService.generate_antigravity_config("/mcp.py", "https://api.example.com")
        assert "cognitivtrust" in cfg["mcpServers"]

    def test_generate_windsurf_config(self):
        from services.governance.ide_config import IDEConfigService

        cfg = IDEConfigService.generate_windsurf_config("/mcp.py", "https://api.example.com")
        assert cfg["mcp_path"] == "/mcp.py"

    def test_generate_windsurf_rules(self):
        from services.governance.ide_config import IDEConfigService

        rules = IDEConfigService.generate_windsurf_rules("https://api.example.com/")
        assert "api.example.com" in rules

    def test_get_all_configs(self):
        from services.governance.ide_config import IDEConfigService

        all_cfg = IDEConfigService.get_all_configs(
            hook_path="/hook.sh",
            mcp_path="/mcp.py",
            backend_url="https://api.example.com",
        )
        assert "claude" in all_cfg
        assert "cursor" in all_cfg
        assert "windsurf" in all_cfg


# ===========================================================================
# services/governance/data_manager.py
# ===========================================================================


class TestGovernanceDataManager:
    def _make_db(self):
        db = MagicMock()
        q = MagicMock()
        db.query.return_value = q
        q.filter.return_value = q
        q.filter_by.return_value = q
        q.order_by.return_value = q
        q.first.return_value = None
        q.all.return_value = []
        q.count.return_value = 0
        q.offset.return_value = q
        q.limit.return_value = q
        return db, q

    def test_get_config_auto_creates_when_no_row(self):
        """When no config row exists, get_config creates a default row and returns its dict."""
        from services.governance.data_manager import GovernanceDataManager

        db, q = self._make_db()
        # Simulate: first query returns None, then after add+commit the row has defaults
        new_row = MagicMock()
        new_row.default_mode = "monitor"
        new_row.fail_open = True
        new_row.ide_overrides = {}
        new_row.blocked_commands = []
        new_row.allowed_domains = []
        # first() returns None initially, then after db.add/commit/refresh the row exists
        q.first.return_value = None
        db.refresh.side_effect = lambda obj: None  # no-op
        # After add+commit, refresh populates the GovernanceConfig instance
        # We patch GovernanceConfig constructor to return new_row
        with patch(
            "services.governance.data_manager.GovernanceConfig",
            return_value=new_row,
        ):
            result = GovernanceDataManager.get_config(db, org_id=1)

        db.add.assert_called_once_with(new_row)
        db.commit.assert_called_once()
        assert result["default_mode"] == "monitor"
        assert result["fail_open"] is True

    def test_get_config_returns_dict_when_found(self):
        from services.governance.data_manager import GovernanceDataManager

        row = MagicMock()
        row.default_mode = "monitor"
        row.fail_open = True
        row.ide_overrides = {}
        row.blocked_commands = []
        row.allowed_domains = []
        db, q = self._make_db()
        q.first.return_value = row
        result = GovernanceDataManager.get_config(db, org_id=1)
        assert result["default_mode"] == "monitor"

    def test_get_policies_returns_empty_list(self):
        from services.governance.data_manager import GovernanceDataManager, _policy_cache

        _policy_cache.clear()
        db, q = self._make_db()
        q.all.return_value = []
        result = GovernanceDataManager.get_policies(db, org_id=99)
        assert result == []

    def test_get_policies_returns_cached(self):
        import time

        from services.governance.data_manager import GovernanceDataManager, _policy_cache

        fake_policy = MagicMock()
        _policy_cache[77] = (time.time(), [fake_policy])
        db, q = self._make_db()
        result = GovernanceDataManager.get_policies(db, org_id=77)
        assert fake_policy in result
        _policy_cache.pop(77, None)

    def test_invalidate_policies(self):
        from services.governance.data_manager import GovernanceDataManager, _policy_cache

        _policy_cache[5] = (0.0, [])
        GovernanceDataManager.invalidate_policies(org_id=5)
        assert 5 not in _policy_cache

    def test_invalidate_config(self):
        from services.governance.data_manager import GovernanceDataManager, _config_cache

        _config_cache[5] = (0.0, {})
        GovernanceDataManager.invalidate_config(org_id=5)
        assert 5 not in _config_cache

    def test_get_trace_history_returns_rows(self):
        from services.governance.data_manager import GovernanceDataManager

        row = MagicMock()
        db, q = self._make_db()
        q.count.return_value = 1
        q.all.return_value = [row]
        rows, total = GovernanceDataManager.get_trace_history(db=db, org_id=1, page=1, page_size=10, filters={})
        assert total == 1
        assert row in rows

    def test_get_trace_history_with_filters(self):
        from services.governance.data_manager import GovernanceDataManager

        db, q = self._make_db()
        q.count.return_value = 0
        q.all.return_value = []
        rows, total = GovernanceDataManager.get_trace_history(
            db=db,
            org_id=1,
            page=1,
            page_size=10,
            filters={
                "event_type": "commit",
                "verdict": "allow",
                "agent_name": "bot",
                "repo_name": "repo",
                "branch_name": "main",
                "user_email": "u@x.com",
            },
        )
        assert total == 0

    def test_get_org_stats(self):
        from services.governance.data_manager import GovernanceDataManager

        mock_session = MagicMock()
        mock_q = MagicMock()
        mock_q.filter.return_value = mock_q
        mock_q.group_by.return_value = mock_q
        mock_q.all.return_value = [("allow", 3), ("block", 1)]
        mock_session.query.return_value = mock_q
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)
        with patch("services.governance.data_manager.get_db_session", return_value=ctx):
            result = GovernanceDataManager.get_org_stats(org_id=1)
        assert "total" in result
        assert result["allow"] == 3
        assert result["block"] == 1

    def test_get_recent_traces(self):
        from services.governance.data_manager import GovernanceDataManager

        mock_session = MagicMock()
        mock_q = MagicMock()
        mock_q.filter.return_value = mock_q
        mock_q.order_by.return_value = mock_q
        mock_q.limit.return_value = mock_q
        mock_q.all.return_value = []
        mock_session.query.return_value = mock_q
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)
        with patch("services.governance.data_manager.get_db_session", return_value=ctx):
            result = GovernanceDataManager.get_recent_traces(org_id=1)
        assert result == []

    def test_buffer_length(self):
        from services.governance.data_manager import GovernanceDataManager

        with patch("core.redis_pool.get_redis") as mock_get_redis:
            mock_redis = MagicMock()
            mock_redis.llen.return_value = 0
            mock_get_redis.return_value = mock_redis
            assert GovernanceDataManager.buffer_length() == 0


# ===========================================================================
# services/governance/telemetry.py
# ===========================================================================


class TestTelemetryService:
    def _make_db(self):
        db = MagicMock()
        q = MagicMock()
        db.query.return_value = q
        q.filter.return_value = q
        q.count.return_value = 5
        q.scalar.return_value = 1000
        q.group_by.return_value = q
        q.all.return_value = [("allow", 5)]
        return db, q

    def test_get_cogs_report(self):
        from services.governance.telemetry import TelemetryService

        db, _ = self._make_db()
        result = TelemetryService.get_cogs_report(db, org_id=1, period_days=7)
        assert result.org_id == 1
        assert result.total_traces == 5

    def test_get_audit_analytics(self):
        from services.governance.telemetry import TelemetryService

        db, _ = self._make_db()
        result = TelemetryService.get_audit_analytics(db, org_id=1, period_days=30)
        assert result.org_id == 1
        assert result.by_user == []


# ===========================================================================
# tasks/integration_tasks.py
# ===========================================================================


class TestIntegrationTasks:
    def _db_ctx(self):
        session = MagicMock()
        session.query.return_value = MagicMock(
            filter=MagicMock(
                return_value=MagicMock(
                    delete=MagicMock(return_value=3),
                    all=MagicMock(return_value=[]),
                )
            )
        )
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx, session

    def test_cleanup_expired_ide_tokens_runs(self):
        from tasks.integration_tasks import cleanup_expired_ide_tokens

        ctx, session = self._db_ctx()
        with patch("tasks.integration_tasks.get_db_session", return_value=ctx):
            result = cleanup_expired_ide_tokens()
        # Should have ran without exception

    def test_cleanup_expired_ide_tokens_operational_error_returns_gracefully(self):
        """OperationalError (transient DB drop) must return a partial result dict
        instead of raising, so Sentry stays quiet (CT-DEV-7X / CT-DEV-81)."""
        from sqlalchemy.exc import OperationalError

        from tasks.integration_tasks import cleanup_expired_ide_tokens

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(side_effect=OperationalError("conn", None, None))
        ctx.__exit__ = MagicMock(return_value=False)

        with patch("tasks.integration_tasks.get_db_session", return_value=ctx):
            result = cleanup_expired_ide_tokens()

        assert result is not None
        assert result.get("error") == "db_connection"

    def test_sync_all_integrations_returns_ok(self):
        from tasks.integration_tasks import sync_all_integrations

        result = sync_all_integrations()
        assert result["ok"] is True


# ===========================================================================
# tasks/document_tasks.py
# ===========================================================================


class TestDocumentTasks:
    def _db_ctx(self, docs=None, latest=None):
        session = MagicMock()
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx, session

    def test_build_processing_sources_raises_on_missing_file(self):
        from tasks.document_tasks import _build_processing_sources

        doc = MagicMock()
        doc.storage_path = "/nonexistent/path/file.txt"
        doc.original_filename = "file.txt"

        with pytest.raises(FileNotFoundError):
            _build_processing_sources([doc])

    def test_build_processing_sources_returns_list(self, tmp_path):
        from tasks.document_tasks import _build_processing_sources

        f = tmp_path / "doc.txt"
        f.write_text("content")
        doc = MagicMock()
        doc.storage_path = str(f)
        doc.original_filename = "doc.txt"
        sources = _build_processing_sources([doc])
        assert len(sources) == 1
        assert sources[0]["name"] == "doc.txt"

    def test_run_policy_engine_for_org_noop_when_no_docs(self):
        from tasks.document_tasks import run_policy_engine_for_org

        ctx, session = self._db_ctx()
        repo_mock = MagicMock()
        repo_mock.list_unprocessed_for_org.return_value = []

        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.document_repo.OrgDocumentRepository", return_value=repo_mock):
                result = run_policy_engine_for_org(org_id=1, trace_id="t1")
        assert result["data"]["status"] == "noop"
        assert result["success"] is True

    def test_run_policy_engine_for_org_processes_docs(self, tmp_path):
        from tasks.document_tasks import run_policy_engine_for_org

        f = tmp_path / "doc.txt"
        f.write_text("content")

        mock_doc = MagicMock()
        mock_doc.storage_path = str(f)
        mock_doc.original_filename = "doc.txt"
        mock_doc.id = 1

        ctx, session = self._db_ctx()
        repo_mock = MagicMock()
        repo_mock.list_unprocessed_for_org.return_value = [mock_doc]
        repo_mock.get_for_org.return_value = mock_doc
        repo_mock.mark_processed.return_value = None

        engine_result = MagicMock()
        engine_result.success = True
        engine_result.data = {"rule_count": 3, "rules_path": "/workspace/rules.yaml"}
        engine_result.elapsed_ms = 100
        engine_result.errors = []

        with patch("database.db.get_db_session", return_value=ctx):
            with patch("database.repositories.document_repo.OrgDocumentRepository", return_value=repo_mock):
                with patch(
                    "integrations.agent_runner.run_policy_distillation_documents_safe", return_value=engine_result
                ):
                    result = run_policy_engine_for_org(org_id=1, trace_id="t2")
        assert result["success"] is True
        assert result["data"]["processed_count"] == 1


# ===========================================================================
# tasks/credential_tasks.py
# ===========================================================================


class TestCredentialTasks:
    def _make_db_with_configs(self, configs):
        db = MagicMock()
        q = MagicMock()
        db.query.return_value = q
        q.filter.return_value = q
        q.all.return_value = configs
        return db

    def test_maintain_returns_zero_when_no_configs(self):
        from tasks.credential_tasks import maintain_plugin_credentials

        db = self._make_db_with_configs([])
        with patch("database.db.SessionLocal", return_value=db):
            with patch("plugins.registry.PluginRegistry") as MockReg:
                MockReg.get.return_value = None
                result = maintain_plugin_credentials()
        assert result["refreshed"] == 0
        assert result["total"] == 0

    def test_maintain_skips_unknown_plugins(self):
        from tasks.credential_tasks import maintain_plugin_credentials

        config = MagicMock()
        config.plugin_id = "unknown_plugin"
        config.status = "connected"
        db = self._make_db_with_configs([config])

        with patch("database.db.SessionLocal", return_value=db):
            with patch("plugins.registry.PluginRegistry") as MockReg:
                MockReg.get.return_value = None
                result = maintain_plugin_credentials()
        assert result["refreshed"] == 0

    def test_maintain_skips_when_no_proactive_refresh_needed(self):
        from tasks.credential_tasks import maintain_plugin_credentials

        config = MagicMock()
        config.plugin_id = "github"
        config.status = "connected"
        config.credentials = None
        db = self._make_db_with_configs([config])
        plugin = MagicMock()

        with patch("database.db.SessionLocal", return_value=db):
            with patch("plugins.registry.PluginRegistry") as MockReg:
                MockReg.get.return_value = plugin
                with patch("services.credential_manager.CredentialManager") as MockCM:
                    MockCM.needs_proactive_refresh.return_value = False
                    result = maintain_plugin_credentials()
        assert result["refreshed"] == 0

    def test_gather_credential_checks_runs(self):
        import asyncio

        from tasks.credential_tasks import _gather_credential_checks

        cm = MagicMock()
        cm.ensure_valid = AsyncMock(return_value=MagicMock(valid=True, extras={}))
        config = MagicMock()
        plugin = MagicMock()
        stored = {}

        results = asyncio.run(_gather_credential_checks([(config, plugin, stored)], cm))
        assert len(results) == 1


# ===========================================================================
# tasks/queues.py — get_celery_queues()
# ===========================================================================


class TestGetCeleryQueues:
    def test_returns_queue_list(self):
        from tasks.queues import QUEUE_CONFIG, get_celery_queues

        queues = get_celery_queues()
        assert len(queues) == len(QUEUE_CONFIG)
        # Each queue should have a name matching QUEUE_CONFIG keys
        names = {q.name for q in queues}
        assert "critical" in names
        assert "governance" in names
        assert "default" in names


# ===========================================================================
# utils/pagination.py — get_pagination dependency
# ===========================================================================


class TestPaginationDependency:
    def test_get_pagination_returns_params(self):
        from utils.pagination import PaginationParams, get_pagination_params

        result = get_pagination_params(page=2, page_size=50)
        assert isinstance(result, PaginationParams)
        assert result.page == 2
        assert result.page_size == 50

    def test_get_pagination_defaults(self):
        from utils.pagination import get_pagination_params

        # Pass explicit defaults (FastAPI Query() can't be called raw)
        result = get_pagination_params(page=1, page_size=20)
        assert result.page == 1
        assert result.page_size == 20


# ===========================================================================
# tasks/chainable_task.py — exception path in _maybe_chain
# ===========================================================================


class TestChainableTaskDispatchException:
    def test_send_task_exception_is_caught(self):
        """When celery.send_task raises, _maybe_chain should not propagate the error."""
        from tasks.chainable_task import _maybe_chain

        meta = {
            "chain_next": "tasks.bar",
            "chain_if_key": None,
            "chain_kwargs": {},
            "chain_context": {"chain_id": "test-id", "chain_depth": 0},
        }
        with patch("tasks.chainable_task.celery") as mock_celery:
            mock_celery.send_task.side_effect = Exception("broker down")
            # Should not raise — exception is logged, not propagated
            _maybe_chain("tasks.foo", {"ok": True}, meta)
        mock_celery.send_task.assert_called_once()


# ===========================================================================
# services/platform_admin_service.py — subscription plan lookup
# ===========================================================================


class TestPlatformAdminService:
    def _make_session_ctx(self, sub_row=None, plan_row=None):
        db = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.filter_by.return_value = q
        # First .first() returns sub_row, second returns plan_row
        q.first.side_effect = [sub_row, plan_row]
        db.query.return_value = q
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=db)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_returns_none_when_no_subscription(self):
        from services.platform_admin_service import PlatformAdminService

        ctx = self._make_session_ctx(sub_row=None)
        with patch("services.platform_admin_service.SessionLocal", return_value=ctx):
            result = PlatformAdminService.get_org_subscription(org_id=1)
        assert result is None

    def test_returns_dict_with_plan_when_found(self):
        from services.platform_admin_service import PlatformAdminService

        sub = MagicMock()
        sub.id = 10
        sub.organization_id = 1
        sub.plan_id = 2
        sub.custom_monthly_limit_usd = None
        sub.status = "active"
        sub.billing_cycle = "monthly"
        sub.current_period_start = None
        sub.current_period_end = None

        plan = MagicMock()
        plan.plan_type = "pro"
        plan.monthly_usage_limit_usd = 500.0

        ctx = self._make_session_ctx(sub_row=sub, plan_row=plan)
        with patch("services.platform_admin_service.SessionLocal", return_value=ctx):
            result = PlatformAdminService.get_org_subscription(org_id=1)
        assert result is not None
        assert result["plan_type"] == "pro"


# ===========================================================================
# tasks/credential_tasks.py — decrypt_field path on credentials
# ===========================================================================


class TestCredentialTasksDecryptPath:
    def _make_db_with_configs(self, configs):
        db = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.all.return_value = configs
        db.query.return_value = q
        return db

    def test_decrypt_credentials_path(self):
        """When config.credentials is set, the task attempts to decrypt it."""
        from tasks.credential_tasks import maintain_plugin_credentials

        config = MagicMock()
        config.plugin_id = "github"
        config.status = "connected"
        config.credentials = "encrypted_data"
        config.credential_status = "valid"
        config.credential_last_validated = None
        config.credential_expires_at = None
        db = self._make_db_with_configs([config])
        plugin = MagicMock()
        plugin.credential_policy.proactive_refresh = False

        with (
            patch("database.db.SessionLocal", return_value=db),
            patch("plugins.registry.PluginRegistry") as MockReg,
            patch("core.security.decrypt_field", return_value='{"access_token": "tok"}'),
            patch("services.credential_manager.CredentialManager") as MockCM,
        ):
            MockReg.get.return_value = plugin
            MockCM.needs_proactive_refresh.return_value = False
            result = maintain_plugin_credentials()

        assert result["refreshed"] == 0


# ===========================================================================
# utils/error_handler.py — error subclass constructors
# ===========================================================================


class TestErrorHandlerClasses:
    def test_triage_error_default_user_message(self):
        from utils.error_handler import TriageError

        e = TriageError("boom")
        assert e.error_code == "TRIAGE_ERROR"
        assert "Triage operation failed" in e.user_message

    def test_service_configuration_error(self):
        from utils.error_handler import ServiceConfigurationError

        e = ServiceConfigurationError("missing config")
        assert e.error_code == "SERVICE_CONFIG_ERROR"
        assert "administrator" in e.user_message.lower()

    def test_service_authentication_error(self):
        from utils.error_handler import ServiceAuthenticationError

        e = ServiceAuthenticationError("bad token")
        assert e.error_code == "SERVICE_AUTH_ERROR"

    def test_external_service_error(self):
        from utils.error_handler import ExternalServiceError

        e = ExternalServiceError("timeout")
        assert "EXTERNAL" in e.error_code
