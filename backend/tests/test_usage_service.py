"""Unit tests for services.usage_service — mocks DB and Redis."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from services.usage_service import COST_PER_TOKEN_USD, UsageService, _get_redis

# ── helpers ───────────────────────────────────────────────────────────


def _mock_session(rows=None, scalar_val=0):
    session = MagicMock()
    q = session.query.return_value
    q.filter.return_value = q
    q.group_by.return_value = q
    q.all.return_value = rows or []
    q.scalar.return_value = scalar_val
    q.first.return_value = None
    return session


@contextmanager
def _mock_session_local(session=None):
    if session is None:
        session = _mock_session()
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    with patch("services.usage_service.SessionLocal", return_value=ctx):
        yield session


# ── _get_redis ────────────────────────────────────────────────────────


class TestGetRedis:
    def test_returns_none_when_redis_unavailable(self):
        """_get_redis swallows exceptions and returns None when Redis is down."""
        with patch("core.redis_pool.get_redis", side_effect=Exception("redis down")):
            r = _get_redis()
        assert r is None


# ── get_org_usage ─────────────────────────────────────────────────────


class TestGetOrgUsage:
    def test_returns_zero_usage_when_no_traces(self):
        with _mock_session_local():
            with patch("services.usage_service._get_redis", return_value=None):
                result = UsageService.get_org_usage(org_id=1)
        assert result["organization_id"] == 1
        assert result["total_tokens"] == 0
        assert result["total_cost_usd"] == 0.0
        assert result["by_member"] == []

    def test_aggregates_token_usage_by_member(self):
        session = _mock_session(rows=[(10, 1000), (20, 500)])

        def user_query_returns(*args):
            q = MagicMock()
            q.filter.return_value = q
            q.all.return_value = [MagicMock(id=10, email="alice@ex.com"), MagicMock(id=20, email="bob@ex.com")]
            return q

        session.query.side_effect = [
            session.query.return_value,  # AgentTrace rows
            user_query_returns(),  # User lookup
        ]

        with _mock_session_local(session):
            with patch("services.usage_service._get_redis", return_value=None):
                result = UsageService.get_org_usage(org_id=1)

        assert result["total_tokens"] == 1500
        assert round(result["total_cost_usd"], 4) == round(1500 * COST_PER_TOKEN_USD, 4)

    def test_daily_period_uses_today_start(self):
        with _mock_session_local():
            with patch("services.usage_service._get_redis", return_value=None):
                result = UsageService.get_org_usage(org_id=1, period="daily")
        assert result["period"] == "daily"

    def test_monthly_period(self):
        with _mock_session_local():
            with patch("services.usage_service._get_redis", return_value=None):
                result = UsageService.get_org_usage(org_id=1, period="monthly")
        assert result["period"] == "monthly"

    def test_redis_cache_hit_returns_cached(self):
        import json

        cached = {"organization_id": 1, "total_tokens": 9999, "from_cache": True}
        redis_mock = MagicMock()
        redis_mock.get.return_value = json.dumps(cached)

        with patch("services.usage_service._get_redis", return_value=redis_mock):
            result = UsageService.get_org_usage(org_id=1)
        assert result["total_tokens"] == 9999
        redis_mock.get.assert_called_once()

    def test_redis_cache_miss_writes_to_cache(self):
        redis_mock = MagicMock()
        redis_mock.get.return_value = None  # cache miss

        with _mock_session_local():
            with patch("services.usage_service._get_redis", return_value=redis_mock):
                UsageService.get_org_usage(org_id=1)
        redis_mock.setex.assert_called_once()

    def test_redis_exception_is_swallowed(self):
        redis_mock = MagicMock()
        redis_mock.get.side_effect = Exception("redis error")

        with _mock_session_local():
            with patch("services.usage_service._get_redis", return_value=redis_mock):
                result = UsageService.get_org_usage(org_id=1)
        assert result["organization_id"] == 1


# ── get_user_usage ────────────────────────────────────────────────────


class TestGetUserUsage:
    def test_returns_user_usage_without_org(self):
        session = _mock_session(scalar_val=100)
        with _mock_session_local(session):
            result = UsageService.get_user_usage(user_id=5)
        assert result["user_id"] == 5
        assert result["tokens"] == 100
        assert result["cost_usd"] == round(100 * COST_PER_TOKEN_USD, 4)

    def test_filters_by_org_when_provided(self):
        session = _mock_session(scalar_val=200)
        with _mock_session_local(session):
            result = UsageService.get_user_usage(user_id=5, org_id=1)
        assert result["tokens"] == 200

    def test_daily_period(self):
        session = _mock_session(scalar_val=50)
        with _mock_session_local(session):
            result = UsageService.get_user_usage(user_id=5, period="daily")
        assert result["period"] == "daily"

    def test_zero_usage_returns_zero_cost(self):
        session = _mock_session(scalar_val=0)
        with _mock_session_local(session):
            result = UsageService.get_user_usage(user_id=5)
        assert result["tokens"] == 0
        assert result["cost_usd"] == 0.0


# ── check_usage_limit ─────────────────────────────────────────────────


class TestCheckUsageLimit:
    def test_allowed_when_no_subscription(self):
        session = _mock_session()
        session.query.return_value.filter.return_value.first.return_value = None

        with _mock_session_local(session):
            result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is True
        assert result["reason"] is None

    def test_allowed_when_no_plan_found(self):
        mock_sub = MagicMock()
        mock_sub.plan_id = 99
        mock_sub.custom_monthly_limit_usd = None
        mock_sub.custom_daily_limit_usd = None

        session = MagicMock()
        session.query.return_value.filter.return_value.first.return_value = mock_sub

        with _mock_session_local(session):
            with patch("services.usage_service._get_redis", return_value=None):
                with patch("api.v1.routes.usage._get_plan_cached", return_value=None):
                    result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is True

    def _make_limit_session(self, monthly_tokens=0, daily_tokens=0, member=None, ml=None):
        """Build a mock session for check_usage_limit with configurable results."""
        mock_sub = MagicMock()
        mock_sub.id = 1
        mock_sub.plan_id = 5
        mock_sub.custom_monthly_limit_usd = None
        mock_sub.custom_daily_limit_usd = None

        mock_plan = MagicMock()
        mock_plan.monthly_usage_limit_usd = 10.0
        mock_plan.daily_usage_limit_usd = 2.0

        session = MagicMock()
        # .first() is called 3 times: OrgSubscription, OrgMember, OrgMemberUsageLimit
        first_returns = [mock_sub, member, ml]
        session.query.return_value.filter.return_value.first.side_effect = first_returns
        # .scalar() is called 2 times: monthly_tokens, daily_tokens
        session.query.return_value.filter.return_value.scalar.side_effect = [monthly_tokens, daily_tokens]

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx, mock_plan

    def test_allowed_below_limits(self):
        ctx, mock_plan = self._make_limit_session(monthly_tokens=100, daily_tokens=10)
        with (
            patch("services.usage_service.SessionLocal", return_value=ctx),
            patch("api.v1.routes.usage._get_plan_cached", return_value=mock_plan),
        ):
            result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is True
        assert result["reason"] is None

    def test_monthly_limit_exceeded(self):
        # 10M tokens × ~0.000002 USD > 10 USD monthly limit
        ctx, mock_plan = self._make_limit_session(monthly_tokens=10_000_000, daily_tokens=0)
        with (
            patch("services.usage_service.SessionLocal", return_value=ctx),
            patch("api.v1.routes.usage._get_plan_cached", return_value=mock_plan),
        ):
            result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is False
        assert result["reason"] == "monthly_limit_exceeded"

    def test_daily_limit_exceeded(self):
        # Well below monthly but over daily
        ctx, mock_plan = self._make_limit_session(monthly_tokens=100, daily_tokens=2_000_000)
        with (
            patch("services.usage_service.SessionLocal", return_value=ctx),
            patch("api.v1.routes.usage._get_plan_cached", return_value=mock_plan),
        ):
            result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is False
        assert result["reason"] == "daily_limit_exceeded"

    def test_member_specific_limit_overrides_plan(self):
        """Member-level override causes daily limit exceeded."""
        mock_member = MagicMock()
        mock_ml = MagicMock()
        mock_ml.monthly_limit_usd = None
        mock_ml.daily_limit_usd = 0.0001  # very tight daily limit

        ctx, mock_plan = self._make_limit_session(
            monthly_tokens=100,
            daily_tokens=500_000,
            member=mock_member,
            ml=mock_ml,
        )
        with (
            patch("services.usage_service.SessionLocal", return_value=ctx),
            patch("api.v1.routes.usage._get_plan_cached", return_value=mock_plan),
        ):
            result = UsageService.check_usage_limit(org_id=1, user_id=10)
        assert result["allowed"] is False
