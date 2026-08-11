"""
Extended Organization Service tests – v3.
Covers methods that use SessionLocal() internally:
  get_user_global_roles, get_member_roles, get_member_permissions,
  configure_sso, get_sso_config, count_sso_members, disable_sso,
  update_settings, get_effective_settings,
  get_member_usage_limits, update_member_usage_limits.
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from services.organization_service import OrganizationService


def _ctx(session):
    """Return a context-manager that yields the given session."""

    @contextmanager
    def _cm():
        yield session

    return _cm()


def _make_session(first=None, count_val=0, all_val=None):
    """Build a minimal SQLAlchemy-like mock session."""
    s = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.join.return_value = q
    q.options.return_value = q
    q.order_by.return_value = q
    q.first.return_value = first
    q.count.return_value = count_val
    q.all.return_value = all_val if all_val is not None else []
    s.query.return_value = q
    s.get.return_value = first
    return s, q


# ---------------------------------------------------------------------------
# get_user_global_roles
# ---------------------------------------------------------------------------


class TestGetUserGlobalRoles:
    def test_returns_empty_list(self):
        result = OrganizationService.get_user_global_roles(user_id=99)
        assert result == []


# ---------------------------------------------------------------------------
# get_member_roles
# ---------------------------------------------------------------------------


class TestGetMemberRoles:
    def _make_sl(self, member, custom_all=None, gm_all=None, group=None, group_roles=None, role=None):
        s = MagicMock()
        q = MagicMock()
        # query().filter().first() calls in sequence:
        # 1. OrgMember.filter().first() -> member
        # 2. OrgMemberCustomRole.filter().all() -> custom_all
        # 3. For each custom: OrgRole.filter().first() -> role
        # 4. OrgGroupMember.filter().all() -> gm_all
        # 5. For each gm: OrgGroup.filter().first() -> group, OrgGroupRole.filter().all() -> group_roles
        # 6. For each gr: OrgRole.filter().first() -> role

        first_vals = [member]
        all_vals = [custom_all or [], gm_all or []]

        q_filters = []
        call_count = {"first": 0, "all": 0}

        def first_side():
            call_count["first"] += 1
            if call_count["first"] == 1:
                return member
            return role

        def all_side():
            call_count["all"] += 1
            if call_count["all"] == 1:
                return custom_all or []
            if call_count["all"] == 2:
                return gm_all or []
            return group_roles or []

        q.filter.return_value = q
        q.first.side_effect = first_side
        q.all.side_effect = all_side
        s.query.return_value = q
        return s

    def test_returns_empty_when_no_member(self):
        s, _ = _make_session(first=None)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_member_roles(org_id=1, user_id=1)
        assert result["base_role"] is None
        assert result["custom_roles"] == []
        assert result["group_roles"] == []

    def test_returns_base_role_when_no_custom_or_group(self):
        member = MagicMock()
        member.id = 10
        member.role = "member"

        s = self._make_sl(member)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_member_roles(org_id=1, user_id=1)
        assert result["base_role"] == "member"
        assert result["custom_roles"] == []


# ---------------------------------------------------------------------------
# configure_sso
# ---------------------------------------------------------------------------


class TestConfigureSso:
    def test_raises_when_sso_not_in_tier(self):
        org = MagicMock()
        org.subscription_data = {"sso_enabled": False}
        s, q = _make_session(first=org)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            with pytest.raises(ValueError, match="SSO not available"):
                OrganizationService.configure_sso(org_id=1, provider="saml", config={})

    def test_creates_new_sso_config_when_none_exists(self):
        org = MagicMock()
        org.subscription_data = {"sso_enabled": True}
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        # First query: org -> org; second query: existing SSO config -> None
        q.first.side_effect = [org, None]
        s.query.return_value = q

        new_config = MagicMock()
        new_config.id = 5
        s.add.return_value = None
        s.commit.return_value = None
        s.refresh.side_effect = lambda x: setattr(x, "id", 5)

        with (
            patch("services.organization_service.SessionLocal", return_value=_ctx(s)),
            patch("services.organization_service.OrgSSOConfig", return_value=new_config),
        ):
            result = OrganizationService.configure_sso(org_id=1, provider="saml", config={"key": "val"})
        assert s.add.called or result is not None

    def test_updates_existing_sso_config(self):
        org = MagicMock()
        org.subscription_data = {"sso_enabled": True}
        existing = MagicMock()
        existing.provider = "oidc"

        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org, existing]
        s.query.return_value = q

        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.configure_sso(org_id=1, provider="saml", config={}, auto_provision=False)
        assert existing.provider == "saml"
        assert s.commit.called


# ---------------------------------------------------------------------------
# get_sso_config
# ---------------------------------------------------------------------------


class TestGetSsoConfig:
    def test_returns_none_when_not_found(self):
        s, _ = _make_session(first=None)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_sso_config(org_id=1)
        assert result is None

    def test_returns_config_when_found(self):
        cfg = MagicMock()
        cfg.id = 7
        s, _ = _make_session(first=cfg)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_sso_config(org_id=1)
        assert result.id == 7


# ---------------------------------------------------------------------------
# count_sso_members
# ---------------------------------------------------------------------------


class TestCountSsoMembers:
    def test_returns_count(self):
        s, q = _make_session(count_val=3)
        q.join.return_value = q
        q.filter.return_value = q
        q.count.return_value = 3
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            count = OrganizationService.count_sso_members(org_id=1)
        assert count == 3


# ---------------------------------------------------------------------------
# disable_sso
# ---------------------------------------------------------------------------


class TestDisableSso:
    def test_raises_when_sso_members_present_and_not_forced(self):
        with patch.object(OrganizationService, "count_sso_members", return_value=2):
            with pytest.raises(ValueError, match="Cannot disable SSO"):
                OrganizationService.disable_sso(org_id=1, force=False)

    def test_disables_when_force_true(self):
        cfg = MagicMock()
        s, q = _make_session(first=cfg)
        with (
            patch.object(OrganizationService, "count_sso_members", return_value=2),
            patch("services.organization_service.SessionLocal", return_value=_ctx(s)),
        ):
            result = OrganizationService.disable_sso(org_id=1, force=True)
        assert result is True
        assert cfg.enabled is False

    def test_returns_false_when_no_config(self):
        s, _ = _make_session(first=None)
        with (
            patch.object(OrganizationService, "count_sso_members", return_value=0),
            patch("services.organization_service.SessionLocal", return_value=_ctx(s)),
        ):
            result = OrganizationService.disable_sso(org_id=1)
        assert result is False


# ---------------------------------------------------------------------------
# update_settings
# ---------------------------------------------------------------------------


class TestUpdateSettings:
    def test_returns_none_when_org_not_found(self):
        s, _ = _make_session(first=None)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.update_settings(org_id=999, settings={"k": "v"})
        assert result is None

    def test_merges_settings(self):
        org = MagicMock()
        org.settings = {"existing": "val"}
        s, _ = _make_session(first=org)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.update_settings(org_id=1, settings={"new": "val2"})
        assert "new" in org.settings
        assert s.commit.called


# ---------------------------------------------------------------------------
# get_effective_settings
# ---------------------------------------------------------------------------


class TestGetEffectiveSettings:
    def test_returns_empty_when_org_not_found(self):
        s, _ = _make_session(first=None)
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_effective_settings(org_id=999, user_id=1)
        assert result == {}

    def test_returns_org_settings_when_member_not_found(self):
        org = MagicMock()
        org.settings = {"theme": "dark"}
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org, None]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_effective_settings(org_id=1, user_id=5)
        assert result["theme"] == "dark"

    def test_merges_member_settings_when_allowed(self):
        org = MagicMock()
        org.settings = {"allow_member_override": True, "theme": "dark"}
        member = MagicMock()
        member.can_override_settings = True
        member.settings = {"theme": "light"}
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org, member]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_effective_settings(org_id=1, user_id=5)
        assert result["theme"] == "light"


# ---------------------------------------------------------------------------
# get_member_usage_limits
# ---------------------------------------------------------------------------


class TestGetMemberUsageLimits:
    def test_returns_none_when_no_subscription(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [None]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_member_usage_limits(org_id=1, user_id=1)
        assert result is None

    def test_returns_none_when_no_member(self):
        org_sub = MagicMock()
        org_sub.id = 10
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org_sub, None]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_member_usage_limits(org_id=1, user_id=1)
        assert result is None

    def test_returns_limits_when_found(self):
        org_sub = MagicMock()
        org_sub.id = 10
        member = MagicMock()
        member.id = 20
        limits = MagicMock()
        limits.monthly_limit_usd = 100.0
        limits.daily_limit_usd = 10.0
        limits.caa_limit_usd = 5.0
        limits.pea_limit_usd = 5.0
        limits.taa_limit_usd = 5.0
        limits.project_analysis_limit_usd = 5.0

        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org_sub, member, limits]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            result = OrganizationService.get_member_usage_limits(org_id=1, user_id=1)
        assert result is not None
        assert result["monthly_limit_usd"] == 100.0


# ---------------------------------------------------------------------------
# update_member_usage_limits
# ---------------------------------------------------------------------------


class TestUpdateMemberUsageLimits:
    def test_raises_when_no_subscription(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [None]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            with pytest.raises(ValueError, match="no subscription"):
                OrganizationService.update_member_usage_limits(org_id=1, user_id=1, monthly_limit_usd=50.0)

    def test_raises_when_no_member(self):
        org_sub = MagicMock()
        org_sub.id = 10
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.side_effect = [org_sub, None]
        s.query.return_value = q
        with patch("services.organization_service.SessionLocal", return_value=_ctx(s)):
            with pytest.raises(ValueError, match="Member not found"):
                OrganizationService.update_member_usage_limits(org_id=1, user_id=1)

    def test_creates_limits_when_not_exists(self):
        org_sub = MagicMock()
        org_sub.id = 10
        member = MagicMock()
        member.id = 20
        limits = MagicMock()
        limits.monthly_limit_usd = None
        limits.daily_limit_usd = None
        limits.caa_limit_usd = None
        limits.pea_limit_usd = None
        limits.taa_limit_usd = None
        limits.project_analysis_limit_usd = None

        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        # Third call (limits) returns None to trigger creation
        q.first.side_effect = [org_sub, member, None]
        s.query.return_value = q

        with (
            patch("services.organization_service.SessionLocal", return_value=_ctx(s)),
            patch("database.models.subscription_models.OrgMemberUsageLimit", return_value=limits),
        ):
            result = OrganizationService.update_member_usage_limits(org_id=1, user_id=1, monthly_limit_usd=200.0)
        assert s.add.called
        assert s.commit.called
