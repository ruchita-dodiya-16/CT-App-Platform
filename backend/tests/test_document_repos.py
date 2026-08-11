"""Tests for document repositories — OrgDocument, ProjectExternalLink, WebhookSubscription repos."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch


def _mock_session():
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    db.scalars.return_value.first.return_value = None
    db.scalar.return_value = 0
    return db


class TestOrgDocumentRepository:
    def test_list_for_org_empty(self):
        db = _mock_session()
        with (
            patch("database.repositories.document_repo.select") as mock_sel,
            patch("database.repositories.document_repo.or_"),
        ):
            chain = MagicMock()
            mock_sel.return_value.where.return_value = chain
            chain.order_by.return_value.limit.return_value.offset.return_value = "stmt"
            from database.repositories.document_repo import OrgDocumentRepository

            repo = OrgDocumentRepository(db)
            result = repo.list_for_org(1)
            assert result == []

    def test_list_for_org_with_category(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["doc1"]
        with (
            patch("database.repositories.document_repo.select") as mock_sel,
            patch("database.repositories.document_repo.or_"),
        ):
            chain = MagicMock()
            mock_sel.return_value.where.return_value = chain
            chain.where.return_value = chain
            chain.order_by.return_value.limit.return_value.offset.return_value = "stmt"
            from database.repositories.document_repo import OrgDocumentRepository

            repo = OrgDocumentRepository(db)
            result = repo.list_for_org(1, category="Policy")
            assert result == ["doc1"]

    def test_count_for_org(self):
        db = _mock_session()
        db.scalar.return_value = 5
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.select_from.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import OrgDocumentRepository

            repo = OrgDocumentRepository(db)
            assert repo.count_for_org(1) == 5

    def test_get_for_org(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import OrgDocumentRepository

            repo = OrgDocumentRepository(db)
            assert repo.get_for_org(1, 42) == sentinel

    def test_get_for_org_not_found(self):
        db = _mock_session()
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import OrgDocumentRepository

            repo = OrgDocumentRepository(db)
            assert repo.get_for_org(1, 99) is None


class TestProjectExternalLinkRepository:
    def test_list_for_project(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["link1", "link2"]
        with patch("database.repositories.document_repo.select") as mock_sel:
            chain = MagicMock()
            mock_sel.return_value.where.return_value = chain
            chain.order_by.return_value.limit.return_value.offset.return_value = "stmt"
            from database.repositories.document_repo import ProjectExternalLinkRepository

            repo = ProjectExternalLinkRepository(db)
            assert repo.list_for_project(5) == ["link1", "link2"]

    def test_get_for_project(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import ProjectExternalLinkRepository

            repo = ProjectExternalLinkRepository(db)
            assert repo.get_for_project(5, 1) == sentinel

    def test_get_for_project_not_found(self):
        db = _mock_session()
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import ProjectExternalLinkRepository

            repo = ProjectExternalLinkRepository(db)
            assert repo.get_for_project(5, 99) is None


class TestWebhookSubscriptionRepository:
    def test_list_for_plugin(self):
        db = _mock_session()
        db.scalars.return_value.all.return_value = ["sub1"]
        with patch("database.repositories.document_repo.select") as mock_sel:
            chain = MagicMock()
            mock_sel.return_value.where.return_value = chain
            chain.order_by.return_value = "stmt"
            from database.repositories.document_repo import WebhookSubscriptionRepository

            repo = WebhookSubscriptionRepository(db)
            assert repo.list_for_plugin(1, "github") == ["sub1"]

    def test_get_subscription(self):
        db = _mock_session()
        sentinel = MagicMock()
        db.scalars.return_value.first.return_value = sentinel
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import WebhookSubscriptionRepository

            repo = WebhookSubscriptionRepository(db)
            assert repo.get_subscription(1, "github", 5) == sentinel

    def test_get_subscription_not_found(self):
        db = _mock_session()
        with patch("database.repositories.document_repo.select") as mock_sel:
            mock_sel.return_value.where.return_value = "stmt"
            from database.repositories.document_repo import WebhookSubscriptionRepository

            repo = WebhookSubscriptionRepository(db)
            assert repo.get_subscription(1, "github", 99) is None
