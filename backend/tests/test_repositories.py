"""Tests for database.repositories (mocked SQLAlchemy sessions)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import pytest


def _mock_session():
    """Create a mock session where scalars/scalar return chainable mocks."""
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    db.scalars.return_value.first.return_value = None
    db.scalar.return_value = 0
    return db


def _patch_select():
    """Patch sqlalchemy select so it returns a chainable MagicMock."""
    mock_stmt = MagicMock()
    mock_stmt.limit.return_value.offset.return_value = mock_stmt
    mock_stmt.where.return_value = mock_stmt
    mock_stmt.where.return_value.order_by.return_value.limit.return_value = mock_stmt
    return patch("sqlalchemy.select", return_value=mock_stmt), patch("sqlalchemy.func")


class TestBaseRepository:
    def test_get_by_id(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        model = MagicMock()
        repo = BaseRepository(db, model)
        db.get.return_value = "found"
        assert repo.get_by_id(1) == "found"
        db.get.assert_called_once_with(model, 1)

    def test_get_all(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        db.scalars.return_value.all.return_value = ["a", "b"]
        with patch("database.repositories.base_repo.select") as mock_sel:
            mock_sel.return_value.limit.return_value.offset.return_value = "stmt"
            repo = BaseRepository(db, MagicMock())
            result = repo.get_all(limit=10, offset=5)
            assert result == ["a", "b"]

    def test_count(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        db.scalar.return_value = 42
        with (
            patch("database.repositories.base_repo.select") as mock_sel,
            patch("database.repositories.base_repo.func") as mock_func,
        ):
            mock_sel.return_value.select_from.return_value = "stmt"
            repo = BaseRepository(db, MagicMock())
            assert repo.count() == 42

    def test_create(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        model = MagicMock()
        repo = BaseRepository(db, model)
        repo.create(name="test")
        db.add.assert_called_once()
        db.flush.assert_called_once()

    def test_update(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        repo = BaseRepository(db, MagicMock())
        instance = MagicMock()
        repo.update(instance, name="new")
        assert instance.name == "new"
        db.flush.assert_called_once()

    def test_delete(self):
        from database.repositories.base_repo import BaseRepository

        db = _mock_session()
        repo = BaseRepository(db, MagicMock())
        instance = MagicMock()
        repo.delete(instance)
        db.delete.assert_called_once_with(instance)
        db.flush.assert_called_once()


class TestUserRepository:
    def test_get_by_email(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.user_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.user_repo import UserRepository

            repo = UserRepository(db)
            result = repo.get_by_email("a@b.com")
            assert result == sentinel


class TestOrganizationRepository:
    def test_get_by_slug(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.org_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.org_repo import OrganizationRepository

            repo = OrganizationRepository(db)
            assert repo.get_by_slug("acme") == sentinel

    def test_get_members(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["m1", "m2"]
        with patch("database.repositories.org_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.org_repo import OrganizationRepository

            repo = OrganizationRepository(db)
            assert repo.get_members(1) == ["m1", "m2"]

    def test_get_roles(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["r1", "r2"]
        with patch("database.repositories.org_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.org_repo import OrganizationRepository

            repo = OrganizationRepository(db)
            assert repo.get_roles(1) == ["r1", "r2"]

    def test_get_repositories(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["repo1"]
        with patch("database.repositories.org_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.org_repo import OrganizationRepository

            repo = OrganizationRepository(db)
            assert repo.get_repositories(1) == ["repo1"]


class TestPermissionGroupRepository:
    def test_list_for_org(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["g1"]
        with patch("database.repositories.permission_group_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.permission_group_repo import PermissionGroupRepository

            repo = PermissionGroupRepository(db)
            assert repo.list_for_org(1) == ["g1"]

    def test_get_by_name(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.permission_group_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.permission_group_repo import PermissionGroupRepository

            repo = PermissionGroupRepository(db)
            assert repo.get_by_name(1, "admins") == sentinel

    def test_get_system_groups(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["sys1"]
        with patch("database.repositories.permission_group_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.permission_group_repo import PermissionGroupRepository

            repo = PermissionGroupRepository(db)
            assert repo.get_system_groups(1) == ["sys1"]

    def test_get_custom_groups(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["cust1"]
        with patch("database.repositories.permission_group_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.permission_group_repo import PermissionGroupRepository

            repo = PermissionGroupRepository(db)
            assert repo.get_custom_groups(1) == ["cust1"]


class TestProjectRepository:
    def test_get_by_slug(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.project_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.project_repo import ProjectRepository

            repo = ProjectRepository(db)
            assert repo.get_by_slug(1, "my-proj") == sentinel

    def test_list_for_org(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["p1"]
        with patch("database.repositories.project_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.project_repo import ProjectRepository

            repo = ProjectRepository(db)
            assert repo.list_for_org(1) == ["p1"]


class TestPluginConfigRepository:
    def test_get_for_org(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.plugin_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.plugin_repo import PluginConfigRepository

            repo = PluginConfigRepository(db)
            assert repo.get_for_org(1, "slack") == sentinel

    def test_list_connected(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["c1", "c2"]
        with patch("database.repositories.plugin_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.plugin_repo import PluginConfigRepository

            repo = PluginConfigRepository(db)
            assert repo.list_connected(1) == ["c1", "c2"]


class TestGovernanceRepos:
    def test_policy_get_active(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["pol1"]
        with patch("database.repositories.governance_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.governance_repo import GovernancePolicyRepository

            repo = GovernancePolicyRepository(db)
            assert repo.get_active_policies(1) == ["pol1"]

    def test_trace_get_recent(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["t1"]
        with (
            patch("database.repositories.governance_repo.select") as mock_sel,
            patch("database.repositories.governance_repo.desc"),
        ):
            mock_sel.return_value.where.return_value.order_by.return_value.limit.return_value = "stmt"
            from database.repositories.governance_repo import AgentTraceRepository

            repo = AgentTraceRepository(db)
            assert repo.get_recent(1) == ["t1"]

    def test_config_get_for_org(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.governance_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.governance_repo import GovernanceConfigRepository

            repo = GovernanceConfigRepository(db)
            assert repo.get_for_org(1) == sentinel
