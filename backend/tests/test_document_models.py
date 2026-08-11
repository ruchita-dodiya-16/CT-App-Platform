"""Tests for document_models — OrgDocument, ProjectExternalLink, WebhookSubscription."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime
from unittest.mock import MagicMock


class TestOrgDocumentToDict:
    def test_to_dict_fields(self):
        from database.models.document_models import OrgDocument

        doc = OrgDocument()
        doc.id = 1
        doc.org_id = 10
        doc.filename = "abc123.pdf"
        doc.original_filename = "policy_v2.pdf"
        doc.category = "Policy"
        doc.content_type = "application/pdf"
        doc.size = 1024
        doc.uploaded_by = 5
        doc.storage_path = "/uploads/org_10/documents/abc123.pdf"
        doc.created_at = datetime(2025, 1, 1, 12, 0, 0)
        doc.updated_at = datetime(2025, 1, 2, 12, 0, 0)

        d = doc.to_dict()
        assert d["id"] == 1
        assert d["org_id"] == 10
        assert d["filename"] == "policy_v2.pdf"
        assert d["category"] == "Policy"
        assert d["content_type"] == "application/pdf"
        assert d["size"] == 1024
        assert d["uploaded_by"] == 5
        assert "2025-01-01" in d["created_at"]
        assert "2025-01-02" in d["updated_at"]

    def test_to_dict_none_dates(self):
        from database.models.document_models import OrgDocument

        doc = OrgDocument()
        doc.id = 2
        doc.org_id = 10
        doc.filename = "test.txt"
        doc.original_filename = "test.txt"
        doc.category = "Other"
        doc.content_type = None
        doc.size = 0
        doc.uploaded_by = None
        doc.storage_path = "/uploads/org_10/documents/test.txt"
        doc.created_at = None
        doc.updated_at = None

        d = doc.to_dict()
        assert d["created_at"] is None
        assert d["uploaded_by"] is None


class TestProjectExternalLinkToDict:
    def test_to_dict_fields(self):
        from database.models.document_models import ProjectExternalLink

        link = ProjectExternalLink()
        link.id = 1
        link.project_id = 5
        link.org_id = 10
        link.name = "Figma Design"
        link.url = "https://figma.com/file/abc"
        link.doc_type = "Design/Figma"
        link.created_by = 3
        link.created_at = datetime(2025, 6, 1)

        d = link.to_dict()
        assert d["id"] == 1
        assert d["project_id"] == 5
        assert d["name"] == "Figma Design"
        assert d["url"] == "https://figma.com/file/abc"
        assert d["doc_type"] == "Design/Figma"
        assert d["created_by"] == 3


class TestWebhookSubscriptionToDict:
    def test_to_dict_fields(self):
        from database.models.document_models import WebhookSubscription

        sub = WebhookSubscription()
        sub.id = 1
        sub.org_id = 10
        sub.plugin_id = "github"
        sub.event_type = "push"
        sub.target_url = "https://example.com/webhook"
        sub.is_active = True
        sub.created_by = 2
        sub.created_at = datetime(2025, 3, 15)

        d = sub.to_dict()
        assert d["id"] == 1
        assert d["plugin_id"] == "github"
        assert d["event_type"] == "push"
        assert d["target_url"] == "https://example.com/webhook"
        assert d["is_active"] is True
