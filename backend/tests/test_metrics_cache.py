"""Tests for services/cache — metrics cache + trace buffer + _trace_persist.

All Redis calls are intercepted with a FakeRedis in-process instance so these
tests run without a live Redis server (CI-safe, fast, fully isolated).

Coverage targets
----------------
services/cache/metrics_cache.py       — cache_key, read/write, invalidate,
                                        write_all_categories, read_all_categories,
                                        prewarm_standard_windows, cache_info,
                                        TTL auto-selection, Redis-down graceful
                                        degradation
services/cache/trace_buffer.py        — push_trace, pop_traces, move_to_dlq,
                                        pending_count, buffer_stats, drain_to_db,
                                        buffer-full guard, Redis-down fallback
services/cache/_trace_persist.py      — persist_batch bulk path, per-row fallback,
                                        column sanitization, required-field defaults

API integration (via test_metrics_api authed_client fixture)
    GET /v1/metrics/engineering — cache HIT, cache MISS + write-through,
                                  ?no_cache=true, ?period_days= shortcut,
                                  ?period_start=&period_end= explicit window
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from unittest.mock import MagicMock, call, patch

import pytest

# ---------------------------------------------------------------------------
# FakeRedis helper — behaves like redis.Redis for the operations we use
# ---------------------------------------------------------------------------


class FakeRedis:
    """Minimal in-memory Redis stub covering setex, get, delete, scan,
    lpop, rpush, llen, hgetall, hincrby, pipeline, and lrange / ltrim."""

    def __init__(self):
        self._store: Dict[str, Any] = {}
        self._ttls: Dict[str, int] = {}
        self._hashes: Dict[str, Dict[str, int]] = {}
        self._lists: Dict[str, list] = {}

    # ── String ops ──────────────────────────────────────────────────────────
    def setex(self, key, ttl, value):
        self._store[key] = value
        self._ttls[key] = ttl

    def get(self, key):
        return self._store.get(key)

    def delete(self, *keys):
        for k in keys:
            self._store.pop(k, None)
            self._ttls.pop(k, None)

    def ttl(self, key):
        return self._ttls.get(key, -2)

    # ── Scan ────────────────────────────────────────────────────────────────
    def scan(self, cursor, match=None, count=100):
        import fnmatch

        all_keys = list(self._store.keys()) + list(self._lists.keys())
        if match:
            matched = [k for k in all_keys if fnmatch.fnmatch(k, match)]
        else:
            matched = all_keys
        return 0, matched  # single-page result

    # ── List ops ────────────────────────────────────────────────────────────
    def rpush(self, key, *values):
        self._lists.setdefault(key, []).extend(values)
        return len(self._lists[key])

    def llen(self, key):
        return len(self._lists.get(key, []))

    def lpop(self, key, count=None):
        lst = self._lists.get(key, [])
        if not lst:
            return None if count is None else []
        if count is None:
            return lst.pop(0)
        popped = lst[:count]
        self._lists[key] = lst[count:]
        return popped

    def lrange(self, key, start, end):
        lst = self._lists.get(key, [])
        if end == -1:
            return lst[start:]
        return lst[start : end + 1]

    def ltrim(self, key, start, end):
        lst = self._lists.get(key, [])
        if end == -1:
            self._lists[key] = lst[start:]
        else:
            self._lists[key] = lst[start : end + 1]

    # ── Hash ops ────────────────────────────────────────────────────────────
    def hincrby(self, key, field, amount=1):
        self._hashes.setdefault(key, {})
        self._hashes[key][field] = self._hashes[key].get(field, 0) + amount
        return self._hashes[key][field]

    def hgetall(self, key):
        return {k: str(v) for k, v in self._hashes.get(key, {}).items()}

    # ── Pipeline ────────────────────────────────────────────────────────────
    def pipeline(self):
        return FakePipeline(self)

    # ── Lock stub ───────────────────────────────────────────────────────────
    def lock(self, *a, **kw):
        m = MagicMock()
        m.acquire.return_value = True
        return m


class FakePipeline:
    def __init__(self, redis: FakeRedis):
        self._r = redis
        self._cmds = []

    def setex(self, key, ttl, value):
        self._cmds.append(("setex", key, ttl, value))
        return self

    def rpush(self, key, *values):
        self._cmds.append(("rpush", key, values))
        return self

    def ttl(self, key):
        self._cmds.append(("ttl", key))
        return self

    def execute(self):
        results = []
        for cmd in self._cmds:
            if cmd[0] == "setex":
                self._r.setex(cmd[1], cmd[2], cmd[3])
                results.append(True)
            elif cmd[0] == "rpush":
                result = self._r.rpush(cmd[1], *cmd[2])
                results.append(result)
            elif cmd[0] == "ttl":
                results.append(self._r.ttl(cmd[1]))
        return results


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PS = datetime(2026, 4, 1, tzinfo=timezone.utc)
_PE = datetime(2026, 4, 30, tzinfo=timezone.utc)
_ORG = 99


def _fake_redis_fixture():
    """Return a patcher context + FakeRedis instance pair."""
    fr = FakeRedis()
    return fr, patch("services.cache.metrics_cache._get_redis", return_value=fr)


# ===========================================================================
# metrics_cache.py
# ===========================================================================


class TestMetricsCacheKey:
    def test_key_is_deterministic(self):
        from services.cache.metrics_cache import cache_key

        k1 = cache_key(1, _PS, _PE, "engineering")
        k2 = cache_key(1, _PS, _PE, "engineering")
        assert k1 == k2

    def test_key_day_truncated(self):
        """Two calls at different times on the same day share a key."""
        from services.cache.metrics_cache import cache_key

        t1 = datetime(2026, 4, 1, 0, 0, 1, tzinfo=timezone.utc)
        t2 = datetime(2026, 4, 1, 23, 59, 59, tzinfo=timezone.utc)
        assert cache_key(1, t1, _PE, "x") == cache_key(1, t2, _PE, "x")

    def test_key_differs_across_orgs(self):
        from services.cache.metrics_cache import cache_key

        assert cache_key(1, _PS, _PE, "x") != cache_key(2, _PS, _PE, "x")

    def test_key_differs_across_categories(self):
        from services.cache.metrics_cache import cache_key

        assert cache_key(1, _PS, _PE, "impact") != cache_key(1, _PS, _PE, "waste")


class TestMetricsCacheReadWrite:
    def test_write_then_read_returns_data(self):
        from services.cache.metrics_cache import read_metrics, write_metrics

        fr, patcher = _fake_redis_fixture()
        with patcher:
            write_metrics(_ORG, _PS, _PE, "engineering", {"total": 42})
            result = read_metrics(_ORG, _PS, _PE, "engineering")
        assert result == {"total": 42}

    def test_miss_returns_none(self):
        from services.cache.metrics_cache import read_metrics

        fr, patcher = _fake_redis_fixture()
        with patcher:
            result = read_metrics(_ORG, _PS, _PE, "missing_cat")
        assert result is None

    def test_ttl_auto_selected_for_7d_window(self):
        from services.cache.metrics_cache import _pick_ttl

        ps = datetime.now(timezone.utc) - timedelta(days=7)
        pe = datetime.now(timezone.utc)
        ttl = _pick_ttl(ps, pe)
        assert ttl > 0
        assert ttl <= 4 * 3600  # 7d window → max 4h TTL

    def test_ttl_auto_selected_for_90d_window(self):
        from services.cache.metrics_cache import _pick_ttl

        ps = datetime.now(timezone.utc) - timedelta(days=90)
        pe = datetime.now(timezone.utc)
        ttl = _pick_ttl(ps, pe)
        assert ttl >= 4 * 3600  # 90d window → longer TTL

    def test_write_metrics_redis_down_does_not_raise(self):
        """Redis failure is swallowed — non-fatal."""
        from services.cache.metrics_cache import write_metrics

        with patch("services.cache.metrics_cache._get_redis", side_effect=Exception("down")):
            write_metrics(_ORG, _PS, _PE, "engineering", {"x": 1})  # no exception

    def test_read_metrics_redis_down_returns_none(self):
        from services.cache.metrics_cache import read_metrics

        with patch("services.cache.metrics_cache._get_redis", side_effect=Exception("down")):
            result = read_metrics(_ORG, _PS, _PE, "engineering")
        assert result is None


class TestWriteAllCategories:
    def test_writes_all_plus_composite_all_key(self):
        from services.cache.metrics_cache import read_all_categories, write_all_categories

        fr, patcher = _fake_redis_fixture()
        cats = {
            "impact_insights": {"prs": 5},
            "workflow_insights": {"traces": 100},
        }
        with patcher:
            write_all_categories(_ORG, _PS, _PE, cats)
            result = read_all_categories(_ORG, _PS, _PE)

        assert result is not None
        assert result["impact_insights"]["prs"] == 5
        assert result["workflow_insights"]["traces"] == 100

    def test_all_key_miss_returns_none(self):
        from services.cache.metrics_cache import read_all_categories

        fr, patcher = _fake_redis_fixture()
        with patcher:
            assert read_all_categories(_ORG, _PS, _PE) is None

    def test_write_all_redis_down_does_not_raise(self):
        from services.cache.metrics_cache import write_all_categories

        with patch("services.cache.metrics_cache._get_redis", side_effect=Exception("down")):
            write_all_categories(_ORG, _PS, _PE, {"x": {}})  # no exception


class TestInvalidateOrg:
    def test_invalidate_removes_all_org_keys(self):
        from services.cache.metrics_cache import invalidate_org, write_metrics

        fr, patcher = _fake_redis_fixture()
        with patcher:
            write_metrics(_ORG, _PS, _PE, "cat1", {"a": 1})
            write_metrics(_ORG, _PS, _PE, "cat2", {"b": 2})
            write_metrics(999, _PS, _PE, "cat1", {"c": 3})  # different org
            deleted = invalidate_org(_ORG)

        # Only the target org keys were deleted
        assert deleted == 2

    def test_invalidate_redis_down_does_not_raise(self):
        from services.cache.metrics_cache import invalidate_org

        with patch("services.cache.metrics_cache._get_redis", side_effect=Exception("down")):
            invalidate_org(_ORG)  # no exception


class TestPrewarmStandardWindows:
    # materialize_all is lazy-imported inside prewarm_standard_windows so we
    # must patch at the canonical module location, not on the cache module.
    _PATCH_TARGET = "services.metrics.engineering_metrics.materialize_all"

    def test_calls_materialize_all_for_each_window(self):
        from services.cache.metrics_cache import STANDARD_WINDOWS_DAYS, prewarm_standard_windows

        mock_db = MagicMock()
        with patch(self._PATCH_TARGET, return_value=13) as mock_mat:
            result = prewarm_standard_windows(mock_db, _ORG)

        assert mock_mat.call_count == len(STANDARD_WINDOWS_DAYS)
        assert all(v == 13 for v in result.values())

    def test_single_window_failure_does_not_abort_others(self):
        from services.cache.metrics_cache import STANDARD_WINDOWS_DAYS, prewarm_standard_windows

        mock_db = MagicMock()
        call_count = [0]

        def _flaky(*a, **kw):
            call_count[0] += 1
            if call_count[0] == 2:
                raise RuntimeError("simulated DB error")
            return 13

        with patch(self._PATCH_TARGET, side_effect=_flaky):
            result = prewarm_standard_windows(mock_db, _ORG)

        # 4 out of 5 windows should succeed
        assert sum(v == 13 for v in result.values()) == len(STANDARD_WINDOWS_DAYS) - 1


class TestCacheInfo:
    def test_returns_entry_list(self):
        from services.cache.metrics_cache import cache_info, write_metrics

        fr, patcher = _fake_redis_fixture()
        with patcher:
            write_metrics(_ORG, _PS, _PE, "engineering", {"x": 1})
            info = cache_info(_ORG)

        assert info["org_id"] == _ORG
        assert info["cached_windows"] >= 1

    def test_redis_down_returns_error_key(self):
        from services.cache.metrics_cache import cache_info

        with patch("services.cache.metrics_cache._get_redis", side_effect=Exception("down")):
            info = cache_info(_ORG)
        assert "error" in info


# ===========================================================================
# trace_buffer.py
# ===========================================================================


class TestTraceBuffer:
    def _make_redis(self):
        fr = FakeRedis()
        patcher = patch("services.cache.trace_buffer._get_redis", return_value=fr)
        return fr, patcher

    def test_push_and_pending_count(self):
        from services.cache.trace_buffer import pending_count, push_trace

        fr, patcher = self._make_redis()
        with patcher:
            push_trace({"org_id": 1, "event_type": "test", "verdict": "allow"})
            assert pending_count() == 1

    def test_pop_traces_returns_dicts(self):
        from services.cache.trace_buffer import pop_traces, push_trace

        fr, patcher = self._make_redis()
        with patcher:
            push_trace({"org_id": 1, "event_type": "a", "verdict": "allow"})
            push_trace({"org_id": 1, "event_type": "b", "verdict": "block"})
            items = pop_traces(10)

        assert len(items) == 2
        assert items[0]["event_type"] == "a"
        assert items[1]["event_type"] == "b"

    def test_pop_traces_empty_returns_empty_list(self):
        from services.cache.trace_buffer import pop_traces

        fr, patcher = self._make_redis()
        with patcher:
            assert pop_traces(10) == []

    def test_buffer_full_drops_trace_and_returns_false(self):
        """Buffer rejects new items when at MAX_BUFFER_SIZE."""
        from services.cache import trace_buffer
        from services.cache.trace_buffer import push_trace

        fr, patcher = self._make_redis()
        with patcher:
            with patch.object(trace_buffer, "MAX_BUFFER_SIZE", 2):
                push_trace({"org_id": 1, "event_type": "a", "verdict": "allow"})
                push_trace({"org_id": 1, "event_type": "b", "verdict": "allow"})
                # Third push should be dropped
                result = push_trace({"org_id": 1, "event_type": "c", "verdict": "allow"})
        assert result is False

    def test_push_redis_down_returns_false(self):
        from services.cache.trace_buffer import push_trace

        with patch("services.cache.trace_buffer._get_redis", side_effect=Exception("down")):
            result = push_trace({"org_id": 1, "event_type": "x", "verdict": "allow"})
        assert result is False

    def test_pending_count_redis_down_returns_minus_one(self):
        from services.cache.trace_buffer import pending_count

        with patch("services.cache.trace_buffer._get_redis", side_effect=Exception("down")):
            assert pending_count() == -1

    def test_move_to_dlq(self):
        from services.cache.trace_buffer import DLQ_KEY, move_to_dlq

        fr, patcher = self._make_redis()
        with patcher:
            move_to_dlq([{"bad": "trace"}])
            assert fr.llen(DLQ_KEY) == 1

    def test_move_to_dlq_redis_down_does_not_raise(self):
        from services.cache.trace_buffer import move_to_dlq

        with patch("services.cache.trace_buffer._get_redis", side_effect=Exception("down")):
            move_to_dlq([{"bad": "trace"}])  # no exception

    def test_buffer_stats_returns_counters(self):
        from services.cache.trace_buffer import buffer_stats, push_trace

        fr, patcher = self._make_redis()
        with patcher:
            push_trace({"org_id": 1, "event_type": "x", "verdict": "allow"})
            stats = buffer_stats()

        assert stats.get("pushed", 0) >= 1

    def test_drain_to_db_calls_persist(self):
        """drain_to_db pops items and delegates to persist_batch."""
        from services.cache.trace_buffer import push_trace

        fr, patcher = self._make_redis()
        mock_db = MagicMock()

        with patcher:
            push_trace({"org_id": 1, "event_type": "x", "verdict": "allow"})

            with patch(
                "services.cache.trace_buffer.pop_traces",
                return_value=[{"org_id": 1, "event_type": "x", "verdict": "allow"}],
            ):
                with patch("services.cache._trace_persist.persist_batch", return_value=[]) as mock_persist:
                    from services.cache.trace_buffer import drain_to_db

                    flushed = drain_to_db(mock_db, batch_size=50)

        assert flushed == 1
        mock_persist.assert_called_once()

    def test_drain_to_db_routes_failures_to_dlq(self):
        from services.cache.trace_buffer import drain_to_db

        fr, patcher = self._make_redis()
        mock_db = MagicMock()
        bad_item = {"org_id": 1, "event_type": "x", "verdict": "allow"}

        with patcher:
            with patch(
                "services.cache.trace_buffer.pop_traces",
                return_value=[bad_item],
            ):
                with patch(
                    "services.cache._trace_persist.persist_batch",
                    return_value=[bad_item],  # all failed
                ):
                    with patch("services.cache.trace_buffer.move_to_dlq") as mock_dlq:
                        flushed = drain_to_db(mock_db, batch_size=50)

        assert flushed == 0
        mock_dlq.assert_called_once_with([bad_item])

    def test_drain_to_db_empty_buffer_returns_zero(self):
        from services.cache.trace_buffer import drain_to_db

        fr, patcher = self._make_redis()
        with patcher:
            assert drain_to_db(MagicMock()) == 0


# ===========================================================================
# _trace_persist.py
# ===========================================================================


class TestTracePersist:
    def _make_session(self):
        """Return a mock SQLAlchemy session that succeeds on execute."""
        s = MagicMock()
        s.execute.return_value = None
        return s

    def test_persist_batch_bulk_success(self):
        """Bulk insert path: session.execute called once, no failures."""
        from services.cache._trace_persist import persist_batch

        session = self._make_session()
        items = [
            {"org_id": 1, "event_type": "beforeSubmitPrompt", "verdict": "allow"},
            {"org_id": 1, "event_type": "afterFileEdit", "verdict": "allow"},
        ]
        # sa_insert is imported lazily inside persist_batch; patch at sqlalchemy level
        with patch("sqlalchemy.insert") as mock_insert:
            mock_insert.return_value = MagicMock()
            failed = persist_batch(session, items)

        assert failed == []
        session.execute.assert_called()
        session.commit.assert_called()

    def test_persist_batch_strips_unknown_columns(self):
        """Only _ALLOWED_COLS are forwarded to the DB insert."""
        from services.cache._trace_persist import _sanitize

        row = {"org_id": 1, "unknown_column": "should_be_gone", "verdict": "allow"}
        out = _sanitize(row)
        assert "unknown_column" not in out
        assert "org_id" in out
        assert "verdict" in out

    def test_persist_batch_sets_defaults(self):
        from services.cache._trace_persist import _sanitize

        row = {"org_id": 1}
        out = _sanitize(row)
        assert out["event_type"] == "unknown"
        assert out["verdict"] == "allow"

    def test_persist_batch_fallback_to_per_row_on_bulk_error(self):
        """On bulk insert failure each row is retried individually."""
        from services.cache._trace_persist import persist_batch

        session = MagicMock()
        call_number = [0]

        def _execute_side_effect(stmt, rows=None):
            call_number[0] += 1
            if call_number[0] == 1:
                raise Exception("bulk error")
            # Per-row calls succeed

        session.execute.side_effect = _execute_side_effect

        items = [
            {"org_id": 1, "event_type": "x", "verdict": "allow"},
            {"org_id": 1, "event_type": "y", "verdict": "allow"},
        ]
        with patch("sqlalchemy.insert") as mock_insert:
            mock_insert.return_value = MagicMock()
            failed = persist_batch(session, items)

        # Both rows succeeded via per-row fallback
        assert failed == []

    def test_persist_batch_per_row_failure_goes_to_failed_list(self):
        """Rows that fail even on individual retry are returned as failures."""
        from services.cache._trace_persist import persist_batch

        session = MagicMock()
        session.execute.side_effect = Exception("always fails")

        items = [{"org_id": 1, "event_type": "x", "verdict": "allow"}]
        with patch("sqlalchemy.insert") as mock_insert:
            mock_insert.return_value = MagicMock()
            failed = persist_batch(session, items)

        assert len(failed) == 1
        assert failed[0]["event_type"] == "x"


# ===========================================================================
# API integration — cache paths
# ===========================================================================


class TestEngineeringMetricsCachePaths:
    """End-to-end tests for the cache HIT / MISS / no_cache paths
    in GET /v1/metrics/engineering without a real DB or Redis."""

    ORG_ID = 55

    @pytest.fixture(autouse=True)
    def _setup_auth(self, client):
        from api.app import app
        from services.rbac import get_current_user

        def _fake_user():
            return {"id": 1, "email": "dev@test.com", "org_id": self.ORG_ID}

        app.dependency_overrides[get_current_user] = _fake_user
        self._client = client
        yield
        app.dependency_overrides.pop(get_current_user, None)

    def test_cache_hit_returns_without_computing(self):
        """When Redis has a warm cache entry the compute functions are not called."""
        cached_data = {
            "impact_insights": {"total_traces": 77},
            "workflow_insights": {},
            "spend_insights": {},
            "task_usage": {},
            "acceptance_rate": {},
            "review_time": {},
            "defect_rate": {},
            "code_turnover": {},
            "feature_velocity": {},
            "lead_time": {},
            "cost_per_feature": {},
            "pre_pr_metrics": {},
            "post_pr_metrics": {},
        }

        with patch(
            "services.cache.metrics_cache.read_all_categories",
            return_value=cached_data,
        ) as mock_read:
            with patch("services.metrics.engineering_metrics.compute_impact_insights") as mock_compute:
                resp = self._client.get("/v1/metrics/engineering")

        assert resp.status_code == 200
        mock_read.assert_called_once()
        mock_compute.assert_not_called()  # DB not touched on cache HIT

    def test_cache_miss_computes_and_writes_back(self):
        """On a cache miss the API computes from DB and writes to Redis."""
        _em = "services.metrics.engineering_metrics"

        compute_fns = [
            f"{_em}.compute_impact_insights",
            f"{_em}.compute_workflow_insights",
            f"{_em}.compute_spend_insights",
            f"{_em}.compute_task_usage",
            f"{_em}.compute_acceptance_rate",
            f"{_em}.compute_review_time",
            f"{_em}.compute_defect_rate",
            f"{_em}.compute_code_turnover",
            f"{_em}.compute_feature_velocity",
            f"{_em}.compute_lead_time",
            f"{_em}.compute_cost_per_feature",
            f"{_em}.compute_pre_pr_metrics",
            f"{_em}.compute_post_pr_metrics",
        ]

        with patch(
            "services.cache.metrics_cache.read_all_categories",
            return_value=None,  # MISS
        ):
            with patch("services.cache.metrics_cache.write_all_categories") as mock_write:
                # Patch all compute functions to return minimal dicts
                patches = [patch(fn, return_value={}) for fn in compute_fns]
                for p in patches:
                    p.start()
                resp = self._client.get("/v1/metrics/engineering")
                for p in patches:
                    p.stop()

        assert resp.status_code == 200
        mock_write.assert_called_once()  # result was cached after compute

    def test_no_cache_param_bypasses_redis(self):
        """?no_cache=true skips the Redis read even when a cached entry exists."""
        _em = "services.metrics.engineering_metrics"
        compute_fns = [
            f"{_em}.compute_impact_insights",
            f"{_em}.compute_workflow_insights",
            f"{_em}.compute_spend_insights",
            f"{_em}.compute_task_usage",
            f"{_em}.compute_acceptance_rate",
            f"{_em}.compute_review_time",
            f"{_em}.compute_defect_rate",
            f"{_em}.compute_code_turnover",
            f"{_em}.compute_feature_velocity",
            f"{_em}.compute_lead_time",
            f"{_em}.compute_cost_per_feature",
            f"{_em}.compute_pre_pr_metrics",
            f"{_em}.compute_post_pr_metrics",
        ]

        with patch("services.cache.metrics_cache.read_all_categories") as mock_read:
            patches = [patch(fn, return_value={}) for fn in compute_fns]
            for p in patches:
                p.start()
            with patch("services.cache.metrics_cache.write_all_categories"):
                resp = self._client.get("/v1/metrics/engineering?no_cache=true")
            for p in patches:
                p.stop()

        assert resp.status_code == 200
        mock_read.assert_not_called()  # Redis bypassed

    def test_period_days_30_accepted(self):
        """?period_days=30 is a valid shortcut for a 30-day window."""
        with patch("services.cache.metrics_cache.read_all_categories", return_value=None):
            _em = "services.metrics.engineering_metrics"
            compute_fns = [
                f"{_em}.compute_impact_insights",
                f"{_em}.compute_workflow_insights",
                f"{_em}.compute_spend_insights",
                f"{_em}.compute_task_usage",
                f"{_em}.compute_acceptance_rate",
                f"{_em}.compute_review_time",
                f"{_em}.compute_defect_rate",
                f"{_em}.compute_code_turnover",
                f"{_em}.compute_feature_velocity",
                f"{_em}.compute_lead_time",
                f"{_em}.compute_cost_per_feature",
                f"{_em}.compute_pre_pr_metrics",
                f"{_em}.compute_post_pr_metrics",
            ]
            patches = [patch(fn, return_value={}) for fn in compute_fns]
            for p in patches:
                p.start()
            with patch("services.cache.metrics_cache.write_all_categories"):
                resp = self._client.get("/v1/metrics/engineering?period_days=30")
            for p in patches:
                p.stop()

        assert resp.status_code == 200
        data = resp.json()
        # Response should carry period_start and period_end ~30 days apart
        if "period_start" in data and data["period_start"]:
            ps = datetime.fromisoformat(data["period_start"].replace("Z", "+00:00"))
            pe = datetime.fromisoformat(data["period_end"].replace("Z", "+00:00"))
            diff = (pe - ps).days
            assert 29 <= diff <= 31

    def test_period_days_out_of_range_rejected(self):
        """period_days must be 1–365; 0 and 400 should cause 422."""
        resp0 = self._client.get("/v1/metrics/engineering?period_days=0")
        resp400 = self._client.get("/v1/metrics/engineering?period_days=400")
        assert resp0.status_code == 422
        assert resp400.status_code == 422

    def test_explicit_period_start_end_accepted(self):
        """?period_start=...&period_end=... works as an explicit window."""
        with patch("services.cache.metrics_cache.read_all_categories", return_value=None):
            _em = "services.metrics.engineering_metrics"
            compute_fns = [
                f"{_em}.compute_impact_insights",
                f"{_em}.compute_workflow_insights",
                f"{_em}.compute_spend_insights",
                f"{_em}.compute_task_usage",
                f"{_em}.compute_acceptance_rate",
                f"{_em}.compute_review_time",
                f"{_em}.compute_defect_rate",
                f"{_em}.compute_code_turnover",
                f"{_em}.compute_feature_velocity",
                f"{_em}.compute_lead_time",
                f"{_em}.compute_cost_per_feature",
                f"{_em}.compute_pre_pr_metrics",
                f"{_em}.compute_post_pr_metrics",
            ]
            patches = [patch(fn, return_value={}) for fn in compute_fns]
            for p in patches:
                p.start()
            with patch("services.cache.metrics_cache.write_all_categories"):
                resp = self._client.get(
                    "/v1/metrics/engineering?period_start=2026-04-01T00:00:00Z&period_end=2026-04-30T23:59:59Z"
                )
            for p in patches:
                p.stop()

        assert resp.status_code == 200

    def test_cache_write_failure_still_returns_200(self):
        """A Redis outage during cache write-back does not break the response."""
        with patch("services.cache.metrics_cache.read_all_categories", return_value=None):
            with patch(
                "services.cache.metrics_cache.write_all_categories",
                side_effect=Exception("Redis down"),
            ):
                _em = "services.metrics.engineering_metrics"
                compute_fns = [
                    f"{_em}.compute_impact_insights",
                    f"{_em}.compute_workflow_insights",
                    f"{_em}.compute_spend_insights",
                    f"{_em}.compute_task_usage",
                    f"{_em}.compute_acceptance_rate",
                    f"{_em}.compute_review_time",
                    f"{_em}.compute_defect_rate",
                    f"{_em}.compute_code_turnover",
                    f"{_em}.compute_feature_velocity",
                    f"{_em}.compute_lead_time",
                    f"{_em}.compute_cost_per_feature",
                    f"{_em}.compute_pre_pr_metrics",
                    f"{_em}.compute_post_pr_metrics",
                ]
                patches = [patch(fn, return_value={}) for fn in compute_fns]
                for p in patches:
                    p.start()
                resp = self._client.get("/v1/metrics/engineering")
                for p in patches:
                    p.stop()

        assert resp.status_code == 200  # Redis failure is non-fatal


# ===========================================================================
# Celery tasks — flush_trace_buffer + prewarm_metrics_cache
# ===========================================================================


class TestFlushTraceBufferTask:
    def test_returns_zero_when_buffer_empty(self):
        with patch("services.cache.trace_buffer.pending_count", return_value=0):
            with patch("database.db.SessionLocal"):
                from tasks.metrics_tasks import flush_trace_buffer

                result = flush_trace_buffer()
        assert result["flushed"] == 0

    def test_calls_drain_to_db_when_items_pending(self):
        mock_db = MagicMock()
        with patch("services.cache.trace_buffer.pending_count", return_value=5):
            with patch("database.db.SessionLocal", return_value=mock_db):
                with patch("services.cache.trace_buffer.drain_to_db", return_value=5) as mock_drain:
                    from tasks.metrics_tasks import flush_trace_buffer

                    result = flush_trace_buffer()
        assert result["flushed"] == 5
        mock_drain.assert_called_once()


class TestPrewarmMetricsCacheTask:
    def test_calls_prewarm_for_active_orgs(self):
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query
        mock_query.distinct.return_value = mock_query
        mock_query.all.return_value = [(1,), (2,)]

        with patch("database.db.SessionLocal", return_value=mock_db):
            with patch(
                "services.cache.metrics_cache.prewarm_standard_windows",
                return_value={"1": 13, "7": 13},
            ) as mock_prewarm:
                from tasks.metrics_tasks import prewarm_metrics_cache

                result = prewarm_metrics_cache()

        assert result["orgs"] == 2
        assert mock_prewarm.call_count == 2
