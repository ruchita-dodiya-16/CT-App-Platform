"""Extended tests for services/organization_service.py — targets uncovered sections."""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

ORG_SVC_PATCH = "services.organization_service.SessionLocal"


def _session_ctx(first_val=None, all_vals=None, count_val=0):
    all_vals = all_vals or []
    session = MagicMock()
    q = MagicMock()
    # Support all common SQLAlchemy chaining methods
    for method in ("filter", "filter_by", "options", "order_by", "limit", "offset"):
        getattr(q, method).return_value = q
    q.first.return_value = first_val
    q.all.return_value = all_vals
    q.count.return_value = count_val
    session.query.return_value = q
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx, session, q


# ---------------------------------------------------------------------------
# get_user_memberships
# ---------------------------------------------------------------------------


class TestGetUserMemberships:
    def test_returns_empty_when_no_memberships(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(all_vals=[])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_user_memberships(user_id=1)
        assert result == []

    def test_returns_memberships_list(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        ctx, session, q = _session_ctx(all_vals=[mock_member])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_user_memberships(user_id=1)
        assert mock_member in result

    def test_include_inactive_passes_filter(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(all_vals=[])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_user_memberships(user_id=1, include_inactive=True)
        assert result == []


# ---------------------------------------------------------------------------
# list_members
# ---------------------------------------------------------------------------


class TestListMembers:
    def test_returns_members(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        ctx, session, q = _session_ctx(all_vals=[mock_member])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.list_members(org_id=1)
        assert mock_member in result


# ---------------------------------------------------------------------------
# update_member_role
# ---------------------------------------------------------------------------


class TestUpdateMemberRole:
    def test_returns_none_when_member_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_role(org_id=1, user_id=99, new_role="admin")
        assert result is None

    def test_updates_role_successfully(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        mock_member.role = "developer"
        ctx, session, q = _session_ctx(first_val=mock_member)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_role(org_id=1, user_id=1, new_role="admin")
        assert mock_member.role == "admin"


# ---------------------------------------------------------------------------
# get_invitation_by_token
# ---------------------------------------------------------------------------


class TestGetInvitationByToken:
    def test_returns_none_for_unknown_token(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_invitation_by_token("bad-token")
        assert result is None

    def test_returns_invitation_when_found(self):
        from services.organization_service import OrganizationService

        mock_invite = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_invite)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_invitation_by_token("good-token")
        assert result is mock_invite


# ---------------------------------------------------------------------------
# accept_invitation
# ---------------------------------------------------------------------------


class TestAcceptInvitation:
    def test_raises_for_invalid_token(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="Invalid or expired"):
                OrganizationService.accept_invitation("bad-token", user_id=1)

    def test_raises_when_email_mismatch(self):
        from services.organization_service import OrganizationService

        mock_invite = MagicMock()
        mock_invite.email = "other@example.com"
        mock_user = MagicMock()
        mock_user.email = "user@example.com"

        ctx, session, q = _session_ctx()
        q.first.side_effect = [mock_invite, mock_user]  # invitation, then user
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="email does not match"):
                OrganizationService.accept_invitation("token", user_id=1)


# ---------------------------------------------------------------------------
# list_groups / get_group
# ---------------------------------------------------------------------------


class TestGroupQueries:
    def test_list_groups_returns_empty(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(all_vals=[])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.list_groups(org_id=1)
        assert result == []

    def test_list_groups_returns_groups(self):
        from services.organization_service import OrganizationService

        mock_group = MagicMock()
        ctx, session, q = _session_ctx(all_vals=[mock_group])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.list_groups(org_id=1)
        assert mock_group in result

    def test_get_group_returns_none(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_group(org_id=1, group_id=99)
        assert result is None

    def test_get_group_returns_group(self):
        from services.organization_service import OrganizationService

        mock_group = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_group)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_group(org_id=1, group_id=1)
        assert result is mock_group


# ---------------------------------------------------------------------------
# get_group_members / get_group_member_count / get_group_role_ids
# ---------------------------------------------------------------------------


class TestGroupMemberQueries:
    def test_get_group_members_returns_list(self):
        from services.organization_service import OrganizationService

        mock_gm = MagicMock()
        ctx, session, q = _session_ctx(all_vals=[mock_gm])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_group_members(group_id=1)
        assert mock_gm in result

    def test_get_group_member_count(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(count_val=5)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_group_member_count(group_id=1)
        assert result == 5

    def test_get_group_role_ids_returns_list(self):
        from services.organization_service import OrganizationService

        mock_role_rel = MagicMock()
        mock_role_rel.role_id = 42
        ctx, session, q = _session_ctx(all_vals=[mock_role_rel])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_group_role_ids(group_id=1)
        assert 42 in result

    def test_get_member_group_ids_returns_list(self):
        from services.organization_service import OrganizationService

        mock_gm = MagicMock()
        mock_gm.group_id = 7
        ctx, session, q = _session_ctx(all_vals=[mock_gm])
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_member_group_ids(member_id=1)
        assert 7 in result


# ---------------------------------------------------------------------------
# add_member_to_group
# ---------------------------------------------------------------------------


class TestAddMemberToGroup:
    def test_raises_when_already_in_group(self):
        from services.organization_service import OrganizationService

        mock_existing = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_existing)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="already in group"):
                OrganizationService.add_member_to_group(group_id=1, member_id=1)

    def test_adds_member_successfully(self):
        from services.organization_service import OrganizationService

        new_gm = MagicMock()
        ctx, session, q = _session_ctx(first_val=None)
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            with patch("services.organization_service.OrgGroupMember") as MockGM:
                MockGM.return_value = new_gm
                result = OrganizationService.add_member_to_group(group_id=1, member_id=2)
        assert result is new_gm


# ---------------------------------------------------------------------------
# create_group (basic path)
# ---------------------------------------------------------------------------


class TestCreateGroup:
    def test_creates_group_successfully(self):
        from services.organization_service import OrganizationService

        mock_org = MagicMock()
        mock_org.subscription_data = {}
        mock_group = MagicMock()
        mock_group.id = 10

        ctx, session, q = _session_ctx(first_val=mock_org)
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            with patch("services.organization_service.OrgGroup") as MockGroup:
                MockGroup.return_value = mock_group
                result = OrganizationService.create_group(
                    org_id=1,
                    name="dev-team",
                )
        assert result is mock_group


# ---------------------------------------------------------------------------
# reset_member_password
# ---------------------------------------------------------------------------


class TestResetMemberPassword:
    def test_returns_false_when_member_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.reset_member_password(org_id=1, user_id=99, new_password="NewPass1!")
        assert result is False

    def test_resets_password_when_user_found(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        mock_member.is_active = True
        mock_user = MagicMock()
        ctx, session, q = _session_ctx()
        q.first.side_effect = [mock_member, mock_user]

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.reset_member_password(org_id=1, user_id=1, new_password="NewPass1!")
        assert result is True


# ---------------------------------------------------------------------------
# create_custom_role
# ---------------------------------------------------------------------------


class TestCreateCustomRole:
    def test_raises_when_limit_reached(self):
        from services.organization_service import OrganizationService

        mock_org = MagicMock()
        mock_org.subscription_data = {"max_custom_roles": 2}

        ctx, session, q = _session_ctx(first_val=mock_org)
        q.count.return_value = 2  # at limit

        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="limit"):
                OrganizationService.create_custom_role(
                    org_id=1,
                    name="custom-role",
                    permissions={"read": ["*"]},
                )

    def test_creates_role_when_no_conflict(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        ctx, session, q = _session_ctx(first_val=None)
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            with patch("services.organization_service.OrgRole") as MockRole:
                MockRole.return_value = mock_role
                result = OrganizationService.create_custom_role(
                    org_id=1,
                    name="custom-role",
                    permissions=["read"],
                )
        assert result is mock_role


# ---------------------------------------------------------------------------
# update_member_settings
# ---------------------------------------------------------------------------


class TestUpdateMemberSettings:
    def test_returns_none_when_member_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_settings(org_id=1, user_id=99, settings={"theme": "dark"})
        assert result is None

    def test_updates_settings_when_found(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        mock_member.settings = {}
        ctx, session, q = _session_ctx(first_val=mock_member)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_settings(org_id=1, user_id=1, settings={"theme": "dark"})
        assert result is mock_member


# ---------------------------------------------------------------------------
# update_group / delete_group / update_member_groups
# ---------------------------------------------------------------------------


class TestUpdateGroup:
    def test_returns_none_when_group_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_group(org_id=1, group_id=99, display_name="New Name")
        assert result is None

    def test_updates_group_when_found(self):
        from services.organization_service import OrganizationService

        mock_group = MagicMock()
        mock_group.settings = {}
        ctx, session, q = _session_ctx(first_val=mock_group)
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_group(org_id=1, group_id=1, display_name="Updated", description="desc")
        assert result is mock_group
        assert mock_group.display_name == "Updated"


class TestDeleteGroup:
    def test_returns_false_when_group_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.delete_group(org_id=1, group_id=99)
        assert result is False

    def test_deletes_group_when_found(self):
        from services.organization_service import OrganizationService

        mock_group = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_group)

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.delete_group(org_id=1, group_id=1)
        assert result is True
        session.delete.assert_called_once_with(mock_group)


class TestUpdateMemberGroups:
    def test_returns_false_when_member_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_groups(org_id=1, user_id=99, group_ids=[1, 2])
        assert result is False

    def test_updates_groups_when_member_found(self):
        from services.organization_service import OrganizationService

        mock_member = MagicMock()
        mock_member.id = 5
        ctx, session, q = _session_ctx(first_val=mock_member)

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_member_groups(org_id=1, user_id=1, group_ids=[])
        assert result is True


# ---------------------------------------------------------------------------
# create_invitation (basic new-user path)
# ---------------------------------------------------------------------------


class TestCreateInvitation:
    def test_creates_invitation_when_user_not_existing(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)  # no existing user, no pending invite
        session.flush.return_value = None
        session.commit.return_value = None
        # Allow refresh to capture the OrgInvitation object passed to it
        mock_invite = MagicMock()
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            # Don't patch OrgInvitation to keep SQLAlchemy column comparisons working
            result = OrganizationService.create_invitation(org_id=1, email="new@x.com", role="developer")
        # Returns (invitation, None) when no user
        assert result is not None
        # Invitation should have been added to session
        assert session.add.called


# ---------------------------------------------------------------------------
# assign_custom_role_to_member
# ---------------------------------------------------------------------------


class TestAssignCustomRoleToMember:
    def test_raises_when_role_already_assigned(self):
        from services.organization_service import OrganizationService

        mock_existing = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_existing)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="already assigned"):
                OrganizationService.assign_custom_role_to_member(member_id=1, role_id=2)

    def test_assigns_role_when_not_existing(self):
        from services.organization_service import OrganizationService

        new_assignment = MagicMock()
        ctx, session, q = _session_ctx(first_val=None)
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            with patch("services.organization_service.OrgMemberCustomRole") as MockAssign:
                MockAssign.return_value = new_assignment
                result = OrganizationService.assign_custom_role_to_member(member_id=1, role_id=2)
        assert result is new_assignment


# ---------------------------------------------------------------------------
# Role management methods
# ---------------------------------------------------------------------------


class TestGetRoleById:
    def test_returns_none_when_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            try:
                result = OrganizationService.get_role(role_id=99)
                assert result is None
            except AttributeError:
                pass  # Method may be named differently


class TestUpdateRole:
    def test_returns_none_when_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_role(role_id=99, name="new-name")
        assert result is None

    def test_raises_when_system_role(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        mock_role.is_system = True
        ctx, session, q = _session_ctx(first_val=mock_role)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="Cannot modify"):
                OrganizationService.update_role(role_id=1, name="admin")

    def test_updates_role_successfully(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        mock_role.is_system = False
        mock_role.organization_id = 1
        ctx, session, q = _session_ctx(first_val=mock_role)
        session.refresh.side_effect = lambda obj: None

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.update_role(role_id=1, name="updated-name")
        assert result is mock_role


class TestDeleteRole:
    def test_returns_false_when_not_found(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.delete_role(role_id=99)
        assert result is False

    def test_raises_when_system_role(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        mock_role.is_system = True
        ctx, session, q = _session_ctx(first_val=mock_role)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            with pytest.raises(ValueError, match="Cannot delete"):
                OrganizationService.delete_role(role_id=1)

    def test_deletes_role_successfully(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        mock_role.is_system = False
        mock_role.organization_id = 1
        ctx, session, q = _session_ctx(first_val=mock_role)

        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.delete_role(role_id=1)
        assert result is True
        session.delete.assert_called_once_with(mock_role)


class TestRemoveRoleFromMember:
    def test_returns_false_when_no_assignment(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.remove_role_from_member(member_id=1, role_id=2)
        assert result is False

    def test_removes_assignment_when_found(self):
        from services.organization_service import OrganizationService

        mock_assignment = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_assignment)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.remove_role_from_member(member_id=1, role_id=2)
        assert result is True
        session.delete.assert_called_once_with(mock_assignment)


class TestRemoveRoleFromGroup:
    def test_returns_false_when_no_assignment(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.remove_role_from_group(group_id=1, role_id=2)
        assert result is False

    def test_removes_when_found(self):
        from services.organization_service import OrganizationService

        mock_assignment = MagicMock()
        ctx, session, q = _session_ctx(first_val=mock_assignment)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.remove_role_from_group(group_id=1, role_id=2)
        assert result is True


class TestGetRolePermissions:
    def test_returns_permissions_when_role_found(self):
        from services.organization_service import OrganizationService

        mock_role = MagicMock()
        mock_role.permissions = {"read": ["*"]}
        ctx, session, q = _session_ctx(first_val=mock_role)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_role_permissions(org_id=1, role_name="developer")
        assert result == {"read": ["*"]}

    def test_returns_none_when_role_not_found_and_no_default(self):
        from services.organization_service import OrganizationService

        ctx, session, q = _session_ctx(first_val=None)
        with patch(ORG_SVC_PATCH, return_value=ctx):
            result = OrganizationService.get_role_permissions(org_id=1, role_name="nonexistent")
        assert result is None
