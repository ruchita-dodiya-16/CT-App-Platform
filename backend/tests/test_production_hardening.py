"""Production hardening test suite.

Tests for:
- Distributed Redis locking (Phase 1.1)
- Webhook event deduplication (Phase 1.2)
- Threat model race conditions — FOR UPDATE + IntegrityError (Phase 1.4)
- Governance trace buffer LRANGE/LTRIM safety (Phase 4.2)
- Webhook signature strict rejection (Phase 3.1)
- Governance trace query param translation (Phase 5A.1)
- GovernanceDataManager real methods (Phase 5A.2)
"""

import hashlib
import importlib
import json
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ── Phase 1.1: Distributed locking ────────────────────────────────────────────


class TestRedisLock:
    def test_lock_acquired_and_released(self):
        """redis_lock yields the lock object and releases on exit."""
        mock_redis = MagicMock()
        mock_lock = MagicMock()
        mock_lock.acquire.return_value = True
        mock_redis.lock.return_value = mock_lock

        with patch("core.redis_pool.get_redis", return_value=mock_redis):
            from core.redis_pool import redis_lock

            with redis_lock("test:key", timeout=10, blocking_timeout=1) as lk:
                assert lk is mock_lock
            mock_lock.release.assert_called_once()

    def test_lock_not_acquired_raises(self):
        """redis_lock raises LockNotAcquired when lock is unavailable."""
        mock_redis = MagicMock()
        mock_lock = MagicMock()
        mock_lock.acquire.return_value = False
        mock_redis.lock.return_value = mock_lock

        with patch("core.redis_pool.get_redis", return_value=mock_redis):
            from core.redis_pool import LockNotAcquired, redis_lock

            raised = False
            try:
                with redis_lock("test:key", blocking_timeout=0):
                    pass
            except LockNotAcquired:
                raised = True
            assert raised

    def test_lock_released_on_body_exception(self):
        """redis_lock releases even when the protected block raises."""
        mock_redis = MagicMock()
        mock_lock = MagicMock()
        mock_lock.acquire.return_value = True
        mock_redis.lock.return_value = mock_lock

        with patch("core.redis_pool.get_redis", return_value=mock_redis):
            from core.redis_pool import redis_lock

            try:
                with redis_lock("test:key"):
                    raise ValueError("body error")
            except ValueError:
                pass
            mock_lock.release.assert_called_once()

    def test_lock_release_ignores_lock_not_owned(self):
        """LockNotOwnedError on release is silently ignored (expired lock)."""
        import redis as redis_lib

        mock_redis = MagicMock()
        mock_lock = MagicMock()
        mock_lock.acquire.return_value = True
        mock_lock.release.side_effect = redis_lib.exceptions.LockNotOwnedError("expired")
        mock_redis.lock.return_value = mock_lock

        with patch("core.redis_pool.get_redis", return_value=mock_redis):
            from core.redis_pool import redis_lock

            # Should not raise despite LockNotOwnedError
            with redis_lock("test:key"):
                pass


# ── Phase 1.2: Webhook deduplication ──────────────────────────────────────────


class TestWebhookDeduplication:
    def test_payload_hash_is_sha256(self):
        """_hash_payload produces a 64-char hex SHA-256 digest."""
        from api.v1.routes.plugins import _hash_payload

        body = b'{"test": "payload"}'
        expected = hashlib.sha256(body).hexdigest()
        assert _hash_payload(body) == expected
        assert len(_hash_payload(body)) == 64


# ── Phase 1.4: Threat model race conditions ───────────────────────────────────


class TestThreatModelRaceCondition:
    def _session_returning(self, existing):
        """Build a mock session context whose with_for_update().first()
        returns *existing*."""
        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        (
            mock_session.query.return_value.filter.return_value.order_by.return_value.with_for_update.return_value.first.return_value
        ) = existing
        return mock_session

    def test_version_1_when_no_prior_baseline(self):
        """create_initial_baseline returns 1 when table is empty."""
        mock_s = self._session_returning(None)
        with patch("services.threat_model_service.get_db_session", return_value=mock_s):
            from services.threat_model_service import ThreatModelService

            v = ThreatModelService.create_initial_baseline(
                project_id=1,
                architecture_mermaid="",
                threat_model={"findings": []},
            )
        assert v == 1

    def test_version_increments_from_existing(self):
        """create_initial_baseline returns existing.version + 1."""
        existing = MagicMock()
        existing.version = 3
        mock_s = self._session_returning(existing)
        with patch("services.threat_model_service.get_db_session", return_value=mock_s):
            from services.threat_model_service import ThreatModelService

            v = ThreatModelService.create_initial_baseline(
                project_id=1,
                architecture_mermaid="",
                threat_model={"findings": [{"title": "X", "severity": "high"}]},
            )
        assert v == 4


# ── Phase 4.2: Trace buffer LRANGE / LTRIM ────────────────────────────────────


class TestTraceBufferLrangeLtrim:
    def _make_redis(self, items):
        mock_redis = MagicMock()
        # First llen() call returns len(items); second (after ltrim) returns 0
        mock_redis.llen.side_effect = [len(items), 0]
        mock_redis.lrange.return_value = items
        mock_redis.ltrim.return_value = True
        return mock_redis

    def test_lrange_used_not_lpop(self):
        """flush_trace_buffer peeks with LRANGE, trims only after DB commit."""
        t1 = json.dumps({"org_id": 1, "event_type": "hook", "verdict": "allow"})
        t2 = json.dumps({"org_id": 1, "event_type": "hook", "verdict": "block"})
        mock_redis = self._make_redis([t1, t2])

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)

        mock_agent_trace = MagicMock()

        # __wrapped__ has self already bound by Celery; call with just batch_size
        import tasks.governance_tasks as gt

        inner = gt.flush_trace_buffer.__wrapped__
        with (
            patch("core.redis_pool.get_redis", return_value=mock_redis),
            patch("database.db.get_db_session", return_value=mock_session),
            patch("database.models.governance_models.AgentTrace", return_value=mock_agent_trace),
        ):
            result = inner(batch_size=10)

        mock_redis.lrange.assert_called_once_with("ct:governance:trace_buffer", 0, 1)
        mock_redis.lpop.assert_not_called()
        mock_redis.ltrim.assert_called_once_with("ct:governance:trace_buffer", 2, -1)
        assert result["flushed"] == 2

    def test_empty_buffer_skips_db(self):
        """flush_trace_buffer returns early without touching DB."""
        mock_redis = MagicMock()
        mock_redis.llen.return_value = 0

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)

        import tasks.governance_tasks as gt

        inner = gt.flush_trace_buffer.__wrapped__
        with (
            patch("core.redis_pool.get_redis", return_value=mock_redis),
            patch("database.db.get_db_session", return_value=mock_session),
        ):
            result = inner(batch_size=10)

        assert result == {"flushed": 0}
        mock_redis.lrange.assert_not_called()


# ── Phase 3.1: Strict webhook signature ──────────────────────────────────────


class TestWebhookSignatureStrict:
    def test_missing_signature_raises_401(self):
        """Raises 401 when x-hub-signature-256 absent and secret configured."""
        with patch("api.v1.routes.plugins._get_webhook_secret", return_value="mysecret"):
            from fastapi import HTTPException

            from api.v1.routes.plugins import _verify_webhook_signature

            raised = False
            try:
                _verify_webhook_signature(
                    plugin_id="github",
                    org_id=1,
                    body=b"{}",
                    headers={},
                )
            except HTTPException as exc:
                assert exc.status_code == 401
                assert "Missing" in exc.detail
                raised = True
            assert raised

    def test_invalid_signature_raises_401(self):
        """Raises 401 when signature header is present but wrong."""
        with patch("api.v1.routes.plugins._get_webhook_secret", return_value="secret"):
            with patch("core.security.verify_github_webhook", return_value=False):
                from fastapi import HTTPException

                from api.v1.routes.plugins import _verify_webhook_signature

                raised = False
                try:
                    _verify_webhook_signature(
                        plugin_id="github",
                        org_id=1,
                        body=b"{}",
                        headers={"x-hub-signature-256": "sha256=bad"},
                    )
                except HTTPException as exc:
                    assert exc.status_code == 401
                    raised = True
                assert raised

    def test_no_secret_skips_verification(self):
        """No-op when no secret is configured (local dev)."""
        with patch("api.v1.routes.plugins._get_webhook_secret", return_value=None):
            from api.v1.routes.plugins import _verify_webhook_signature

            _verify_webhook_signature("github", 1, b"{}", {})


# ── Phase 5A.1: Trace query param translation ─────────────────────────────────


def _translate_trace_params(params: dict) -> dict:
    """Mirror of getTraces() translation logic from api.js."""
    backend: dict = {}
    page_size = params.get("page_size") or params.get("limit") or 50
    backend["page_size"] = page_size
    if "page" in params:
        backend["page"] = params["page"]
    elif "offset" in params:
        backend["page"] = int(params["offset"]) // int(page_size) + 1
    else:
        backend["page"] = 1
    if "agent_name" in params or "agent" in params:
        backend["agent_name"] = params.get("agent_name") or params.get("agent")
    if "verdict" in params:
        v = params["verdict"]
        backend["verdict"] = "warn" if v == "monitor" else v
    for k in ("event_type", "repo_name", "branch_name", "user_email"):
        if k in params:
            backend[k] = params[k]
    return backend


class TestTraceQueryParamTranslation:
    def test_defaults(self):
        r = _translate_trace_params({})
        assert r["page"] == 1
        assert r["page_size"] == 50

    def test_limit_becomes_page_size(self):
        assert _translate_trace_params({"limit": 25})["page_size"] == 25

    def test_offset_to_page(self):
        assert _translate_trace_params({"limit": 25, "offset": 50})["page"] == 3

    def test_agent_becomes_agent_name(self):
        r = _translate_trace_params({"agent": "cursor-bot"})
        assert r["agent_name"] == "cursor-bot"
        assert "agent" not in r

    def test_monitor_verdict_becomes_warn(self):
        assert _translate_trace_params({"verdict": "monitor"})["verdict"] == "warn"

    def test_allow_verdict_unchanged(self):
        assert _translate_trace_params({"verdict": "allow"})["verdict"] == "allow"

    def test_extra_filters_pass_through(self):
        r = _translate_trace_params({"event_type": "hook", "repo_name": "o/r"})
        assert r["event_type"] == "hook"
        assert r["repo_name"] == "o/r"


# ── Phase 5A.2: GovernanceDataManager real methods ───────────────────────────


class TestGovernanceDataManagerReal:
    def _session(self):
        s = MagicMock()
        s.__enter__ = MagicMock(return_value=s)
        s.__exit__ = MagicMock(return_value=False)
        return s

    def test_get_org_stats_structure(self):
        """get_org_stats always returns {allow, block, warn, total} keys."""
        s = self._session()
        s.query.return_value.filter.return_value.group_by.return_value.all.return_value = []

        import services.governance.data_manager as dm

        importlib.reload(dm)
        with patch.object(dm, "get_db_session", return_value=s):
            result = dm.GovernanceDataManager.get_org_stats(org_id=1)
        assert set(result.keys()) == {"allow", "block", "warn", "total"}
        assert result["total"] == 0

    def test_get_org_stats_aggregates_verdicts(self):
        """get_org_stats sums rows from DB correctly."""
        rows = [("allow", 10), ("block", 3), ("warn", 5)]
        s = self._session()
        # The query chain in get_org_stats:
        # session.query(...).filter(..., created_at >= ...).group_by(...).all()
        s.query.return_value.filter.return_value.group_by.return_value.all.return_value = rows

        import services.governance.data_manager as dm

        importlib.reload(dm)
        with patch.object(dm, "get_db_session", return_value=s):
            result = dm.GovernanceDataManager.get_org_stats(org_id=1)
        assert result["allow"] == 10
        assert result["block"] == 3
        assert result["warn"] == 5
        assert result["total"] == 18

    def test_buffer_length_reads_redis_llen(self):
        """buffer_length() returns Redis llen for trace_buffer key."""
        mock_redis = MagicMock()
        mock_redis.llen.return_value = 7
        with patch("core.redis_pool.get_redis", return_value=mock_redis):
            import services.governance.data_manager as dm

            importlib.reload(dm)
            length = dm.GovernanceDataManager.buffer_length()
        mock_redis.llen.assert_called_once_with("ct:governance:trace_buffer")
        assert length == 7

    def test_buffer_length_zero_on_error(self):
        """buffer_length() returns 0 when Redis is down."""
        with patch("core.redis_pool.get_redis", side_effect=Exception("redis down")):
            import services.governance.data_manager as dm

            importlib.reload(dm)
            assert dm.GovernanceDataManager.buffer_length() == 0
