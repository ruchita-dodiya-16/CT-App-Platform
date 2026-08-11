"""Tests for the Forge event normalizer."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from plugins.platform.atlassian_forge.event_normalizer import (
    EVT_BLOG_CREATED,
    EVT_HEARTBEAT,
    EVT_ISSUE_CREATED,
    EVT_ISSUE_UPDATED,
    EVT_LIFECYCLE_INSTALLED,
    EVT_LIFECYCLE_UNINSTALLED,
    EVT_PAGE_CREATED,
    EVT_PAGE_UPDATED,
    ForgeEventNormalizer,
)
from tests.fixtures.forge_payloads import (
    FAKE_INSTALLATION_ID,
    make_confluence_page_created_payload,
    make_confluence_page_updated_payload,
    make_heartbeat_payload,
    make_jira_issue_created_payload,
    make_jira_issue_updated_payload,
    make_lifecycle_installed_payload,
    make_lifecycle_uninstalled_payload,
)


@pytest.fixture
def normalizer():
    return ForgeEventNormalizer()


def test_jira_issue_created(normalizer):
    payload = make_jira_issue_created_payload()
    event = normalizer.normalize("jira:issueCreated", payload)
    assert event is not None
    assert event.event_type == EVT_ISSUE_CREATED
    assert event.entity_id == "SEC-42"
    assert event.title == "Security vulnerability in auth module"
    assert event.actor == "CognitivTrust Bot"
    assert event.source_plugin_id == "atlassian_forge_jira"


def test_jira_issue_updated(normalizer):
    payload = make_jira_issue_updated_payload()
    event = normalizer.normalize("jira:issueUpdated", payload)
    assert event is not None
    assert event.event_type == EVT_ISSUE_UPDATED
    assert event.entity_id == "SEC-42"


def test_confluence_page_created(normalizer):
    payload = make_confluence_page_created_payload()
    event = normalizer.normalize("confluence:pageCreated", payload)
    assert event is not None
    assert event.event_type == EVT_PAGE_CREATED
    assert event.entity_id == "123456"
    assert event.title == "Security Incident Response Runbook"
    assert event.source_plugin_id == "atlassian_forge_confluence"


def test_confluence_page_updated(normalizer):
    payload = make_confluence_page_updated_payload()
    event = normalizer.normalize("confluence:pageUpdated", payload)
    assert event is not None
    assert event.event_type == EVT_PAGE_UPDATED


def test_lifecycle_installed(normalizer):
    payload = make_lifecycle_installed_payload()
    event = normalizer.normalize("lifecycle", payload)
    assert event is not None
    assert event.event_type == EVT_LIFECYCLE_INSTALLED
    assert event.entity_id == FAKE_INSTALLATION_ID
    assert event.source_plugin_id == "atlassian_forge"


def test_lifecycle_uninstalled(normalizer):
    payload = make_lifecycle_uninstalled_payload()
    event = normalizer.normalize("lifecycle", payload)
    assert event is not None
    assert event.event_type == EVT_LIFECYCLE_UNINSTALLED


def test_heartbeat(normalizer):
    event = normalizer.normalize("heartbeat", make_heartbeat_payload())
    assert event is not None
    assert event.event_type == EVT_HEARTBEAT


def test_unknown_event_type_returns_none(normalizer):
    event = normalizer.normalize("unknown:eventType", {})
    assert event is None


def test_is_jira_event(normalizer):
    assert normalizer.is_jira_event("jira:issueCreated") is True
    assert normalizer.is_jira_event("confluence:pageCreated") is False
    assert normalizer.is_jira_event("lifecycle") is False


def test_is_confluence_event(normalizer):
    assert normalizer.is_confluence_event("confluence:pageCreated") is True
    assert normalizer.is_confluence_event("jira:issueCreated") is False


def test_is_lifecycle_event(normalizer):
    assert normalizer.is_lifecycle_event("lifecycle") is True
    assert normalizer.is_lifecycle_event("heartbeat") is False
