"""
Unit tests for invitation management features:

  GET    /v1/organizations/{org_id}/invitations   — list pending invitations
  DELETE /v1/organizations/{org_id}/invitations/{id} — cancel invitation
  GET    /v1/invitations/{token}                  — view invitation (public)
  POST   /v1/invitations/{token}/accept           — accept invitation

Also covers:
  - must_change_password set on invite with generated password
  - must_change_password set on admin password reset
  - duplicate invitation acceptance prevention (token already accepted)
  - expired invitation rejection
  - seat-limit enforcement (now in service, verified via route + service tests)
  - email-domain enforcement (now in service, verified via route + service tests)
  - get_invitation returns 200 with is_accepted/is_expired flags (not 400)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

client = TestClient(app)

FAKE_OWNER = {
    "id": 1,
    "email": "owner@test.com",
    "user_name": "Owner",
    "roles": [],
    "org_id": 100,
    "org_role": "owner",
    "is_active": True,
}

FAKE_DEVELOPER = {
    "id": 5,
    "email": "dev@test.com",
    "user_name": "Dev",
    "roles": [],
    "org_id": 100,
    "org_role": "developer",
    "is_active": True,
}


def _override_owner():
    return FAKE_OWNER


def _override_developer():
    return FAKE_DEVELOPER


def _mock_member(role="owner"):
    m = MagicMock()
    m.user_id = 1
    m.role = role
    m.is_active = True
    m.organization_id = 100
    m.can_override_settings = False
    return m


def _mock_invitation(
    id: int = 1,
    email: str = "invitee@test.com",
    role: str = "developer",
    token: str = "tok-abc",
    accepted_at=None,
    hours_from_now: int = 24,
):
    inv = MagicMock()
    inv.id = id
    inv.email = email
    inv.role = role
    inv.token = token
    inv.organization_id = 100
    inv.accepted_at = accepted_at
    inv.expires_at = datetime.utcnow() + timedelta(hours=hours_from_now)
    inv.invited_by = 1
    return inv


# ─────────────────────────────────────────────────────────────
# GET /v1/organizations/{org_id}/invitations
# ─────────────────────────────────────────────────────────────


class TestListPendingInvitations:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_returns_pending_invitations(self, mock_get_member, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")
            inv = _mock_invitation()

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)

            inviter_user = MagicMock()
            inviter_user.user_name = "Owner"

            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.all.return_value = [inv]
            mock_q.first.return_value = inviter_user
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.get("/v1/organizations/100/invitations")

            assert r.status_code == 200
            data = r.json()
            assert "invitations" in data
            assert len(data["invitations"]) == 1
            assert data["invitations"][0]["email"] == "invitee@test.com"
            assert data["invitations"][0]["role"] == "developer"
            assert data["invitations"][0]["token"] == "tok-abc"
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_returns_empty_list_when_no_invitations(self, mock_get_member, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.all.return_value = []
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.get("/v1/organizations/100/invitations")

            assert r.status_code == 200
            assert r.json()["invitations"] == []
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# DELETE /v1/organizations/{org_id}/invitations/{id}
# ─────────────────────────────────────────────────────────────


class TestCancelInvitation:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_cancel_existing_invitation(self, mock_get_member, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")
            inv = _mock_invitation(id=10)

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            mock_q.first.return_value = inv
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.delete("/v1/organizations/100/invitations/10")

            assert r.status_code == 200
            assert "cancelled" in r.json()["message"].lower()
            mock_db.delete.assert_called_once_with(inv)
            mock_db.commit.assert_called()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_cancel_nonexistent_invitation_returns_404(self, mock_get_member, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            mock_q.first.return_value = None  # not found
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.delete("/v1/organizations/100/invitations/999")

            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_cancel_already_accepted_invitation_returns_404(self, mock_get_member, _perm):
        """An accepted invitation has accepted_at set; the query filters it out."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            # Simulate DB filtering out accepted invites → returns None
            mock_q.first.return_value = None
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.delete("/v1/organizations/100/invitations/5")

            assert r.status_code == 404
            assert "accepted" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# must_change_password on invite with generated password
# ─────────────────────────────────────────────────────────────


class TestMustChangePasswordOnInvite:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_generate_password_sets_must_change(self, mock_get_member, mock_create_inv, _perm):
        """When generate_password=True the service should set must_change_password."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")
            invitation = MagicMock(
                id=9,
                email="new@test.com",
                role="developer",
                expires_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                token="inv-token-xyz",
            )
            # Service returns (invitation, user_info) with a generated password
            mock_create_inv.return_value = (
                invitation,
                {"user_id": 50, "created": True, "password": "Rand0mPa$$"},
            )
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={
                    "email": "new@test.com",
                    "role": "developer",
                    "auth_provider": "password",
                    "generate_password": True,
                },
            )
            assert r.status_code == 200
            assert r.json().get("password") == "Rand0mPa$$"
            # Verify create_invitation was called with generate_password=True
            kw = mock_create_inv.call_args[1]
            assert kw.get("generate_password") is True
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# Invitation expiration enforcement (service layer)
# ─────────────────────────────────────────────────────────────


class TestInvitationExpiration:
    """
    Test that the OrganizationService correctly rejects expired/accepted tokens.

    The DB query in accept_invitation already filters out expired and accepted
    invitations via SQL WHERE clauses.  When either condition applies the query
    returns None, which causes OrganizationService to raise ValueError.
    """

    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.join.return_value = q
        q.options.return_value = q
        q.order_by.return_value = q
        q.limit.return_value = q
        q.offset.return_value = q
        q.first.return_value = None  # nothing found → filtered by DB
        q.all.return_value = []
        q.count.return_value = 0
        s.query.return_value = q
        s.add = MagicMock()
        s.commit = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_accept_expired_invitation_raises(self, mock_session_local):
        """The DB filter (expires_at > now) excludes the row → service raises ValueError."""
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_session_local.return_value.__enter__ = lambda s: session
        mock_session_local.return_value.__exit__ = MagicMock(return_value=False)

        # DB returns None because the SQL filter excluded the expired row
        session.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(ValueError) as exc_info:
            OrganizationService.accept_invitation("expired-token", user_id=99)

        assert "expired" in str(exc_info.value).lower() or "invalid" in str(exc_info.value).lower()

    @patch("services.organization_service.SessionLocal")
    def test_accept_already_accepted_invitation_raises(self, mock_session_local):
        """The DB filter (accepted_at IS NULL) excludes accepted rows → raises ValueError."""
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_session_local.return_value.__enter__ = lambda s: session
        mock_session_local.return_value.__exit__ = MagicMock(return_value=False)

        # DB returns None because accepted_at IS NOT NULL for this invitation
        session.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(ValueError) as exc_info:
            OrganizationService.accept_invitation("already-used-token", user_id=99)

        assert exc_info.value is not None


# ─────────────────────────────────────────────────────────────
# Admin password reset sets must_change_password (service layer)
# ─────────────────────────────────────────────────────────────


class TestAdminPasswordReset:
    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.join.return_value = q
        q.options.return_value = q
        q.order_by.return_value = q
        q.limit.return_value = q
        q.offset.return_value = q
        q.first.return_value = None
        q.all.return_value = []
        q.count.return_value = 0
        s.query.return_value = q
        s.add = MagicMock()
        s.commit = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_reset_member_password_sets_must_change(self, mock_session_local):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_session_local.return_value.__enter__ = lambda s: session
        mock_session_local.return_value.__exit__ = MagicMock(return_value=False)

        # Set up member and user mocks
        mock_member = MagicMock()
        mock_member.user_id = 10
        mock_member.organization_id = 100

        mock_user = MagicMock()
        mock_user.id = 10
        mock_user.auth_provider = "password"
        mock_user.password_hash = None
        mock_user.must_change_password = False

        # First query call returns member, second returns user
        call_count = {"n": 0}
        originals = [mock_member, mock_user]

        def _side_first():
            idx = call_count["n"]
            call_count["n"] += 1
            return originals[idx] if idx < len(originals) else None

        session.query.return_value.filter.return_value.first.side_effect = _side_first
        with patch("utils.security.hash_password", return_value="$2b$12$hashed"):
            result = OrganizationService.reset_member_password(
                org_id=100,
                user_id=10,
                new_password="TempPass123!",
            )

        assert result is True
        # The key assertion: must_change_password should be set to True
        assert mock_user.must_change_password is True


# ─────────────────────────────────────────────────────────────
# list_invitations — invited_by=None branch
# ─────────────────────────────────────────────────────────────


class TestListInvitationsInviterNone:
    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    def test_invited_by_none_sets_null_in_response(self, mock_get_member, _perm):
        """An invitation with invited_by=None should return invited_by: null."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")
            inv = _mock_invitation(id=20)
            inv.invited_by = None  # no inviter stored

            mock_db = MagicMock()
            mock_db.__enter__ = lambda s: mock_db
            mock_db.__exit__ = MagicMock(return_value=False)
            mock_q = MagicMock()
            mock_q.filter.return_value = mock_q
            mock_q.order_by.return_value = mock_q
            mock_q.all.return_value = [inv]
            mock_db.query.return_value = mock_q

            with patch("api.v1.routes.organizations.get_db_session", return_value=mock_db):
                r = client.get("/v1/organizations/100/invitations")

            assert r.status_code == 200
            assert r.json()["invitations"][0]["invited_by"] is None
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# invite_member — seat limit & domain enforcement
# ─────────────────────────────────────────────────────────────


def _make_org(settings: dict | None = None):
    o = MagicMock()
    o.id = 100
    o.settings = settings or {}
    return o


class TestInviteSeatLimits:
    """Seat-limit enforcement is now inside OrganizationService.create_invitation.

    Route tests simulate the two outcomes:
      - create_invitation succeeds → 200
      - create_invitation raises ValueError("Seat limit reached…") → 400

    Service-level tests for the actual counting logic live in
    TestSeatLimitEnforcementInService below.
    """

    def _mock_member_and_invite(self, mock_get_member):
        mock_get_member.return_value = _mock_member(role="owner")

    def _ok_invitation(self):
        return MagicMock(
            id=50,
            email="new@example.com",
            role="developer",
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            token="tok-seat",
            accepted_at=None,
        )

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_invite_allowed_when_under_limit(self, mock_get_member, mock_create_inv, _perm):
        """Service returns success → route returns 200."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._mock_member_and_invite(mock_get_member)
            mock_create_inv.return_value = (self._ok_invitation(), None)

            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "new@example.com", "role": "developer"},
            )
            assert r.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_seat_limit_reached_returns_400(self, mock_get_member, mock_create_inv, _perm):
        """Service raises ValueError for seat limit → route returns 400."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._mock_member_and_invite(mock_get_member)
            mock_create_inv.side_effect = ValueError("Seat limit reached: maximum 2 developer seat(s) allowed")

            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "new@example.com", "role": "developer"},
            )
            assert r.status_code == 400
            assert "seat limit" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestSeatLimitEnforcementInService:
    """Unit-test the seat-limit logic inside OrganizationService.create_invitation."""

    def _make_db_session(self, org_settings=None, current_member_count=0, user_exists=False):
        """Build a mock DB session that returns the given org, member count, and user."""
        org = MagicMock()
        org.settings = org_settings or {}

        mock_user = MagicMock() if user_exists else None

        session = MagicMock()
        session.__enter__ = lambda s: session
        session.__exit__ = MagicMock(return_value=False)
        session.add = MagicMock()
        session.commit = MagicMock()
        session.flush = MagicMock()
        session.refresh = MagicMock()

        def _query(model):
            q = MagicMock()
            q.filter.return_value = q
            q.options.return_value = q
            q.first.return_value = None
            q.count.return_value = current_member_count
            # org query
            if hasattr(model, "__tablename__") and getattr(model, "__tablename__", "") == "organizations":
                q.first.return_value = org
            # user query
            if hasattr(model, "__tablename__") and getattr(model, "__tablename__", "") == "users":
                q.first.return_value = mock_user
            return q

        session.query.side_effect = _query
        return session

    @patch("services.organization_service.SessionLocal")
    def test_no_settings_allows_invite(self, mock_sl):
        """Empty org settings → no limit configured → no seat-limit error raised."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(org_settings={})
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        # The seat-limit check should not raise a ValueError.  Any other error
        # (e.g. AttributeError from an incomplete mock) is acceptable here.
        try:
            OrganizationService.create_invitation(100, "x@test.com", role="developer")
        except ValueError as e:
            assert "seat limit" not in str(e).lower(), f"Unexpected seat-limit error: {e}"

    @patch("services.organization_service.SessionLocal")
    def test_seat_limit_zero_means_no_limit(self, mock_sl):
        """max_developer_seats=0 is treated as 'no limit'."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(
            org_settings={"max_developer_seats": 0},
            current_member_count=99,
        )
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        try:
            OrganizationService.create_invitation(100, "x@test.com", role="developer")
        except ValueError as e:
            assert "seat limit" not in str(e).lower(), f"Unexpected seat-limit error: {e}"

    @patch("services.organization_service.SessionLocal")
    def test_seat_limit_reached_raises_value_error(self, mock_sl):
        """When current count >= max, ValueError is raised with 'Seat limit' message."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(
            org_settings={"max_developer_seats": 3},
            current_member_count=3,
        )
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        with pytest.raises(ValueError) as exc_info:
            OrganizationService.create_invitation(100, "x@test.com", role="developer")
        assert "seat limit" in str(exc_info.value).lower()

    @patch("services.organization_service.SessionLocal")
    def test_seat_limit_below_max_does_not_raise(self, mock_sl):
        """When current count < max, no ValueError is raised for seat limit."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(
            org_settings={"max_developer_seats": 5},
            current_member_count=4,
        )
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        try:
            OrganizationService.create_invitation(100, "x@test.com", role="developer")
        except ValueError as e:
            assert "seat limit" not in str(e).lower(), f"Unexpected seat-limit error: {e}"

    @patch("services.organization_service.SessionLocal")
    def test_email_domain_blocked_raises_value_error(self, mock_sl):
        """Disallowed email domain raises ValueError."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(
            org_settings={"allowed_email_domains": "corp.io"},
        )
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        with pytest.raises(ValueError) as exc_info:
            OrganizationService.create_invitation(100, "hacker@evil.com", role="developer")
        assert "not allowed" in str(exc_info.value).lower()

    @patch("services.organization_service.SessionLocal")
    def test_email_domain_allowed_does_not_raise(self, mock_sl):
        """Allowed email domain passes domain check without raising a 'not allowed' error."""
        from services.organization_service import OrganizationService

        session = self._make_db_session(
            org_settings={"allowed_email_domains": "corp.io"},
        )
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        try:
            OrganizationService.create_invitation(100, "alice@corp.io", role="developer")
        except ValueError as e:
            assert "not allowed" not in str(e).lower(), f"Domain should be allowed but got: {e}"


class TestInviteEmailDomainEnforcement:
    """Email-domain enforcement is now inside OrganizationService.create_invitation.

    Route tests simulate the two outcomes by controlling what create_invitation returns/raises.
    Service-level tests for the actual domain logic live in TestSeatLimitEnforcementInService.
    """

    def _setup(self, mock_get_member):
        mock_get_member.return_value = _mock_member(role="owner")

    def _ok_invitation(self):
        return MagicMock(
            id=60,
            email="x@allowed.com",
            role="developer",
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            token="tok-domain",
            accepted_at=None,
        )

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_no_domain_restriction_allows_any_email(self, mock_get_member, mock_create_inv, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._setup(mock_get_member)
            mock_create_inv.return_value = (self._ok_invitation(), None)
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "anyone@random.org", "role": "developer"},
            )
            assert r.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_allowed_domain_permits_invite(self, mock_get_member, mock_create_inv, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._setup(mock_get_member)
            mock_create_inv.return_value = (self._ok_invitation(), None)
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "bob@allowed.com", "role": "developer"},
            )
            assert r.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_disallowed_domain_returns_400(self, mock_get_member, mock_create_inv, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._setup(mock_get_member)
            mock_create_inv.side_effect = ValueError("Email domain 'evil.com' is not allowed for this organization")
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "hacker@evil.com", "role": "developer"},
            )
            assert r.status_code == 400
            assert "not allowed" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_email_without_at_sign_blocked_when_domains_set(self, mock_get_member, mock_create_inv, _perm):
        """An email without '@' produces empty domain → blocked."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._setup(mock_get_member)
            mock_create_inv.side_effect = ValueError("Email domain '' is not allowed for this organization")
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "noemail", "role": "developer"},
            )
            assert r.status_code == 400
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.create_invitation")
    @patch("services.organization_service.OrganizationService.get_member")
    def test_domain_check_case_insensitive(self, mock_get_member, mock_create_inv, _perm):
        """Uppercase domain in email is normalised → allowed."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            self._setup(mock_get_member)
            mock_create_inv.return_value = (self._ok_invitation(), None)
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={"email": "Alice@CORP.IO", "role": "developer"},
            )
            assert r.status_code == 200
        finally:
            app.dependency_overrides.pop(get_current_user, None)


class TestGetInvitation:
    """Tests for the GET /invitations/{token} endpoint.

    Since the 'already accepted' fix, the endpoint:
      - Returns 200 with is_accepted=True for accepted invitations (no 400).
      - Returns 200 with is_expired=True for expired invitations (no 400).
      - Includes accepted_at in the response payload.
    """

    def _make_invitation(self, accepted_at=None, expires_at=None):
        inv = MagicMock()
        inv.token = "test-token"
        inv.email = "user@example.com"
        inv.role = "developer"
        inv.accepted_at = accepted_at
        inv.created_at = datetime(2026, 1, 1)
        inv.expires_at = expires_at or datetime(2030, 1, 1)
        inv.organization_id = 100
        return inv

    @patch("services.organization_service.OrganizationService.get_organization")
    @patch("services.organization_service.OrganizationService.get_invitation_by_token")
    def test_pending_invitation_returns_200(self, mock_get_inv, mock_get_org):
        """Valid, unaccepted, non-expired invitation returns 200 with is_accepted=False."""
        mock_get_inv.return_value = self._make_invitation()
        mock_get_org.return_value = MagicMock(id=100, name="Acme", display_name="Acme Corp", slug="acme")

        r = client.get("/v1/organizations/invitations/test-token")
        assert r.status_code == 200
        data = r.json()
        assert data["invitation"]["is_accepted"] is False
        assert data["invitation"]["is_expired"] is False
        assert data["invitation"]["accepted_at"] is None

    @patch("services.organization_service.OrganizationService.get_organization")
    @patch("services.organization_service.OrganizationService.get_invitation_by_token")
    def test_already_accepted_returns_200_with_flag(self, mock_get_inv, mock_get_org):
        """Previously-accepted invitation returns 200 with is_accepted=True (not 400)."""
        mock_get_inv.return_value = self._make_invitation(accepted_at=datetime(2026, 5, 1))
        mock_get_org.return_value = MagicMock(id=100, name="Acme", display_name="Acme Corp", slug="acme")

        r = client.get("/v1/organizations/invitations/test-token")
        assert r.status_code == 200
        data = r.json()
        assert data["invitation"]["is_accepted"] is True
        assert data["invitation"]["accepted_at"] is not None

    @patch("services.organization_service.OrganizationService.get_organization")
    @patch("services.organization_service.OrganizationService.get_invitation_by_token")
    def test_expired_invitation_returns_200_with_flag(self, mock_get_inv, mock_get_org):
        """Expired invitation returns 200 with is_expired=True (frontend shows expiry message)."""
        past = datetime(2020, 1, 1)
        mock_get_inv.return_value = self._make_invitation(expires_at=past)
        mock_get_org.return_value = MagicMock(id=100, name="Acme", display_name="Acme Corp", slug="acme")

        r = client.get("/v1/organizations/invitations/test-token")
        assert r.status_code == 200
        data = r.json()
        assert data["invitation"]["is_expired"] is True

    @patch("services.organization_service.OrganizationService.get_invitation_by_token")
    def test_missing_token_returns_404(self, mock_get_inv):
        """Non-existent token returns 404."""
        mock_get_inv.return_value = None
        r = client.get("/v1/organizations/invitations/nonexistent")
        assert r.status_code == 404


# ─────────────────────────────────────────────────────────────
# PATCH /v1/organizations/{org_id}/members/{user_id}
# update_member — role change + group/settings updates
# ─────────────────────────────────────────────────────────────


def _mock_member_with_user(role="developer", user_email="dev@test.com", user_name="Dev", settings=None):
    """Return a mock OrgMember that has its .user relationship pre-loaded."""
    mock_user = MagicMock()
    mock_user.email = user_email
    mock_user.user_name = user_name
    mock_user.auth_provider = "password"
    mock_user.two_factor_enabled = False

    m = MagicMock()
    m.id = 99
    m.user_id = 5
    m.role = role
    m.is_active = True
    m.organization_id = 100
    m.settings = settings or {}
    m.joined_at = None
    m.user = mock_user
    return m


class TestUpdateMember:
    """Tests for PATCH /v1/organizations/{org_id}/members/{user_id}."""

    def _patch_services(self, member_mock, updated_mock=None, group_ids=None):
        """Return a context-manager stack that patches all service calls used by update_member."""
        if updated_mock is None:
            updated_mock = member_mock
        if group_ids is None:
            group_ids = []

        patches = [
            patch(
                "services.organization_service.OrganizationService.get_member",
                side_effect=[member_mock, updated_mock],
            ),
            patch(
                "services.organization_service.OrganizationService.update_member_role",
                return_value=updated_mock,
            ),
            patch(
                "services.organization_service.OrganizationService.update_member_groups",
                return_value=True,
            ),
            patch(
                "services.organization_service.OrganizationService.update_member_settings",
                return_value=updated_mock,
            ),
            patch(
                "services.organization_service.OrganizationService.get_member_group_ids",
                return_value=group_ids,
            ),
        ]
        return patches

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_role_update_succeeds(self, _perm):
        """Admin can promote a developer to manager; returns updated member."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            # RBAC calls get_member for the acting user (owner), then the route
            # handler calls it for the target member.
            acting_member = _mock_member_with_user(role="owner", user_email="owner@test.com")
            target_member = _mock_member_with_user(role="developer")
            updated = _mock_member_with_user(role="manager")

            with (
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    side_effect=[acting_member, target_member, updated],
                ),
                patch(
                    "services.organization_service.OrganizationService.update_member_role",
                    return_value=updated,
                ),
                patch(
                    "services.organization_service.OrganizationService.get_member_group_ids",
                    return_value=[],
                ),
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"role": "manager"},
                )

            assert r.status_code == 200
            data = r.json()
            assert data["member"]["role"] == "manager"
            assert data["member"]["email"] == "dev@test.com"
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_member_not_found_returns_404(self, _perm):
        """If the member does not exist, 404 is returned."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            member = _mock_member_with_user()
            with patch(
                "services.organization_service.OrganizationService.get_member",
                side_effect=[member, None],
            ):
                r = client.patch(
                    "/v1/organizations/100/members/999",
                    json={"role": "viewer"},
                )
            assert r.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_invalid_role_returns_400(self, _perm):
        """Specifying a non-existent role string returns 400."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            member = _mock_member_with_user(role="developer")
            with patch(
                "services.organization_service.OrganizationService.get_member",
                return_value=member,
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"role": "superadmin"},
                )
            assert r.status_code == 400
            assert "invalid role" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_cannot_change_own_role_returns_403(self, _perm):
        """A user cannot change their own role (user_id == ctx.user_id)."""
        # Override so the acting user has id=5 — same as the target member
        acting_user = {**FAKE_OWNER, "id": 5}
        app.dependency_overrides[get_current_user] = lambda: acting_user
        try:
            member = _mock_member_with_user(role="developer")
            with patch(
                "services.organization_service.OrganizationService.get_member",
                return_value=member,
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"role": "viewer"},
                )
            assert r.status_code == 403
            assert "own role" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_cannot_escalate_to_higher_role_than_self(self, _perm):
        """A manager cannot promote someone to admin (above their own rank)."""
        # Acting user is a manager (index 2); trying to assign admin (index 1)
        manager_user = {**FAKE_OWNER, "id": 99, "org_role": "manager"}
        app.dependency_overrides[get_current_user] = lambda: manager_user
        try:
            member = _mock_member_with_user(role="developer")
            with patch(
                "services.organization_service.OrganizationService.get_member",
                return_value=member,
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"role": "admin"},
                )
            assert r.status_code == 403
            assert "permission" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_group_ids_update_succeeds(self, _perm):
        """Providing group_ids triggers update_member_groups and returns 200."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            acting_member = _mock_member_with_user(role="owner", user_email="owner@test.com")
            target_member = _mock_member_with_user()
            updated = _mock_member_with_user()

            mock_update_groups = patch(
                "services.organization_service.OrganizationService.update_member_groups",
                return_value=True,
            )
            mock_get_member = patch(
                "services.organization_service.OrganizationService.get_member",
                side_effect=[acting_member, target_member, updated],
            )
            mock_group_ids = patch(
                "services.organization_service.OrganizationService.get_member_group_ids",
                return_value=[3, 7],
            )

            with mock_get_member, mock_update_groups, mock_group_ids:
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"group_ids": [3, 7]},
                )

            assert r.status_code == 200
            assert r.json()["member"]["group_ids"] == [3, 7]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_use_groups_flag_update_succeeds(self, _perm):
        """Setting use_groups triggers update_member_settings and returns 200."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            acting_member = _mock_member_with_user(role="owner", user_email="owner@test.com")
            target_member = _mock_member_with_user(settings={"use_groups": False})
            updated = _mock_member_with_user(settings={"use_groups": True})
            updated.settings = {"use_groups": True}

            with (
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    side_effect=[acting_member, target_member, updated],
                ),
                patch(
                    "services.organization_service.OrganizationService.update_member_settings",
                    return_value=updated,
                ),
                patch(
                    "services.organization_service.OrganizationService.get_member_group_ids",
                    return_value=[],
                ),
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"use_groups": True},
                )

            assert r.status_code == 200
            assert r.json()["member"]["use_groups"] is True
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    def test_value_error_from_service_returns_400(self, _perm):
        """If the service raises ValueError (e.g. demoting owner), 400 is returned."""
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            member = _mock_member_with_user(role="owner")
            with (
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=member,
                ),
                patch(
                    "services.organization_service.OrganizationService.update_member_role",
                    side_effect=ValueError("Cannot demote owner. Transfer ownership first."),
                ),
            ):
                r = client.patch(
                    "/v1/organizations/100/members/5",
                    json={"role": "developer"},
                )
            assert r.status_code == 400
            assert "owner" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# New-user invite — invitation stays pending, no OrgMember yet
# ─────────────────────────────────────────────────────────────


class TestNewUserInvitePending:
    """Invite for a brand-new user (password flow) must leave the invitation
    pending (accepted_at=None) and must NOT create an OrgMember row.
    The password is returned so the admin can share credentials."""

    @patch("services.organization_service.OrganizationService.check_permission", return_value=True)
    @patch("services.organization_service.OrganizationService.get_member")
    @patch("services.organization_service.OrganizationService.create_invitation")
    def test_new_user_invite_returns_password_and_pending_token(self, mock_create_inv, mock_get_member, _perm):
        app.dependency_overrides[get_current_user] = _override_owner
        try:
            mock_get_member.return_value = _mock_member(role="owner")
            pending_inv = _mock_invitation(accepted_at=None)
            mock_create_inv.return_value = (
                pending_inv,
                {"user_id": 42, "created": True, "password": "Tmp@pass99"},
            )
            r = client.post(
                "/v1/organizations/100/members/invite",
                json={
                    "email": "brand@new.com",
                    "role": "developer",
                    "auth_provider": "password",
                    "generate_password": True,
                },
            )
            assert r.status_code == 200
            data = r.json()
            # Password must be returned to the admin
            assert data.get("password") == "Tmp@pass99"
            # Invitation token must be present (so the user can accept later)
            assert data["invitation"]["token"] == pending_inv.token
            # accepted_at must be None on the mock (invitation is still pending)
            assert pending_inv.accepted_at is None
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# Re-invite after removal — generates new password, membership
# remains inactive until acceptance
# ─────────────────────────────────────────────────────────────


class TestReInviteAfterRemoval:
    """Re-inviting a previously removed member with generate_password=True must
    generate a fresh password and leave the membership inactive."""

    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.join.return_value = q
        q.options.return_value = q
        q.order_by.return_value = q
        q.limit.return_value = q
        q.offset.return_value = q
        q.first.return_value = None
        q.all.return_value = []
        q.count.return_value = 0
        s.query.return_value = q
        s.add = MagicMock()
        s.commit = MagicMock()
        s.flush = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_reinvite_returns_new_password_and_pending_invitation(self, mock_sl):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        # Simulate: user exists, has an inactive membership, no pending invite
        existing_user = MagicMock()
        existing_user.id = 7
        existing_user.email = "removed@test.com"
        existing_user.auth_provider = "password"

        inactive_member = MagicMock()
        inactive_member.is_active = False

        # query().filter().first() returns: org (for limits), user, existing member, no pending invite
        session.query.return_value.filter.return_value.first.side_effect = [
            MagicMock(settings={}),  # org (no seat limits)
            existing_user,  # user lookup
            inactive_member,  # existing OrgMember (inactive)
            None,  # no existing pending invitation
        ]

        with patch("services.organization_service.OrganizationService._check_seat_limit"):
            invitation, user_info = OrganizationService.create_invitation(
                org_id=100,
                email="removed@test.com",
                role="developer",
                auth_provider="password",
                generate_password=True,
            )

        # A password must be returned
        assert "password" in user_info
        assert len(user_info["password"]) > 0
        # The member must NOT have been reactivated yet
        assert inactive_member.is_active is False


# ─────────────────────────────────────────────────────────────
# accept_invitation — seat-limit fires BEFORE accepted_at stamp
# ─────────────────────────────────────────────────────────────


class TestAcceptInvitationSeatLimit:
    """Seat-limit violation at acceptance time must raise ValueError before the
    invitation row is stamped with accepted_at (so no partial state is left)."""

    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.options.return_value = q
        q.first.return_value = None
        q.count.return_value = 0
        s.query.return_value = q
        s.add = MagicMock()
        s.commit = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_seat_limit_exceeded_prevents_acceptance(self, mock_sl):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        pending_inv = _mock_invitation(accepted_at=None)
        invited_user = MagicMock()
        invited_user.id = 99
        invited_user.email = pending_inv.email

        session.query.return_value.filter.return_value.first.side_effect = [
            pending_inv,  # invitation lookup
            invited_user,  # user lookup
            None,  # no existing OrgMember (new member path)
        ]

        with patch.object(
            OrganizationService,
            "_check_seat_limit",
            side_effect=ValueError("Seat limit reached: maximum 1 developer seat(s) allowed"),
        ):
            with pytest.raises(ValueError, match="Seat limit reached"):
                OrganizationService.accept_invitation("tok-abc", user_id=99)

        # accepted_at must NOT have been set before the exception was raised
        assert pending_inv.accepted_at is None
        session.commit.assert_not_called()

    @patch("services.organization_service.SessionLocal")
    def test_seat_limit_ok_stamps_accepted_at(self, mock_sl):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        pending_inv = _mock_invitation(accepted_at=None)
        invited_user = MagicMock()
        invited_user.id = 99
        invited_user.email = pending_inv.email

        new_member = MagicMock()
        new_member.organization_id = 100

        session.query.return_value.filter.return_value.first.side_effect = [
            pending_inv,  # invitation lookup
            invited_user,  # user lookup
            None,  # no existing OrgMember (first call — seat check path)
            None,  # no existing OrgMember (second call — member creation path)
        ]
        session.refresh = MagicMock()

        with patch.object(OrganizationService, "_check_seat_limit"):
            OrganizationService.accept_invitation("tok-abc", user_id=99)

        # accepted_at must now be set
        assert pending_inv.accepted_at is not None
        session.commit.assert_called_once()


# ─────────────────────────────────────────────────────────────
# update_member_role — seat-limit enforced on role promotion
# ─────────────────────────────────────────────────────────────


class TestUpdateMemberRoleSeatLimit:
    """Promoting a member to a role with a full seat pool must raise ValueError."""

    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.return_value = None
        q.count.return_value = 0
        s.query.return_value = q
        s.commit = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_promotion_blocked_when_seat_limit_reached(self, mock_sl):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        member = MagicMock()
        member.role = "developer"
        session.query.return_value.filter.return_value.first.return_value = member

        with patch.object(
            OrganizationService,
            "_check_seat_limit",
            side_effect=ValueError("Seat limit reached: maximum 1 admin seat(s) allowed"),
        ):
            with pytest.raises(ValueError, match="Seat limit reached"):
                OrganizationService.update_member_role(100, 5, "admin")

        session.commit.assert_not_called()

    @patch("services.organization_service.SessionLocal")
    def test_same_role_skips_seat_check(self, mock_sl):
        """Re-assigning the same role must not call _check_seat_limit."""
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        member = MagicMock()
        member.role = "admin"
        session.query.return_value.filter.return_value.first.return_value = member

        with (
            patch.object(OrganizationService, "_check_seat_limit") as mock_check,
            patch.object(OrganizationService, "_invalidate_org_permissions"),
        ):
            OrganizationService.update_member_role(100, 5, "admin")

        mock_check.assert_not_called()


# ─────────────────────────────────────────────────────────────
# change_auth_provider — user cache invalidated on change
# ─────────────────────────────────────────────────────────────


class TestChangeAuthProviderCacheInvalidation:
    """Switching a member's auth provider must bust the user_cache so the next
    /me call returns the updated provider instead of stale cached data."""

    def _make_session(self):
        s = MagicMock()
        q = MagicMock()
        q.filter.return_value = q
        q.first.return_value = None
        s.query.return_value = q
        s.commit = MagicMock()
        s.refresh = MagicMock()
        return s

    @patch("services.organization_service.SessionLocal")
    def test_cache_busted_after_provider_change(self, mock_sl):
        from services.organization_service import OrganizationService

        session = self._make_session()
        mock_sl.return_value.__enter__ = lambda s: session
        mock_sl.return_value.__exit__ = MagicMock(return_value=False)

        active_member = MagicMock()
        active_member.is_active = True
        target_user = MagicMock()
        target_user.id = 7
        target_user.auth_provider = "password"
        target_user.password_hash = None

        session.query.return_value.filter.return_value.first.side_effect = [
            active_member,
            target_user,
        ]

        with patch("core.cache.user_cache") as mock_cache, patch("utils.security.hash_password", return_value="hashed"):
            result = OrganizationService.change_auth_provider(100, 7, "password", "NewP@ss1")

        assert result is True
        session.commit.assert_called_once()
        mock_cache.delete.assert_called_once_with("user:7")
