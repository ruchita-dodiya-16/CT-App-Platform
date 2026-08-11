"""Sample Forge webhook payloads for testing.

Provides realistic fixture data for FIT tokens, lifecycle events,
and product events (Jira + Confluence).
"""

from __future__ import annotations

import time
from typing import Any, Dict

# ── FIT token payload (decoded claims) ────────────────────────────────────────

FAKE_INSTALLATION_ID = "ari:cloud:ecosystem::installation/test-install-123"
FAKE_APP_ID = "ari:cloud:ecosystem::app/test-app-uuid"
FAKE_CLOUD_ID = "test-cloud-id-456"
FAKE_API_BASE_URL = f"https://api.atlassian.com/ex/jira/{FAKE_CLOUD_ID}"
FAKE_SITE_URL = "https://testcompany.atlassian.net"
FAKE_SYSTEM_TOKEN = "forge-system-token-xyz"
FAKE_SIGNING_SECRET = "test-signing-secret-32-chars-long!!"


def make_fit_claims() -> Dict[str, Any]:
    """Return a sample decoded FIT payload."""
    return {
        "iss": "ari:cloud:ecosystem",
        "aud": "forge-remote",
        "iat": int(time.time()) - 10,
        "exp": int(time.time()) + 290,
        "ari": FAKE_INSTALLATION_ID,
        "app": {"id": FAKE_APP_ID},
        "context": {
            "apiBaseUrl": FAKE_API_BASE_URL,
            "siteUrl": FAKE_SITE_URL,
        },
    }


def make_lifecycle_installed_payload() -> Dict[str, Any]:
    return {
        "eventType": "avi:forge:app:installed",
        "installationId": FAKE_INSTALLATION_ID,
        "apiBaseUrl": FAKE_API_BASE_URL,
        "context": {
            "apiBaseUrl": FAKE_API_BASE_URL,
            "siteUrl": FAKE_SITE_URL,
            "cloudId": FAKE_CLOUD_ID,
        },
    }


def make_lifecycle_uninstalled_payload() -> Dict[str, Any]:
    return {
        "eventType": "avi:forge:app:uninstalled",
        "installationId": FAKE_INSTALLATION_ID,
        "context": {"cloudId": FAKE_CLOUD_ID},
    }


def make_heartbeat_payload() -> Dict[str, Any]:
    return {"type": "heartbeat", "timestamp": int(time.time())}


def make_jira_issue_created_payload() -> Dict[str, Any]:
    return {
        "issue": {
            "id": "10001",
            "key": "SEC-42",
            "self": f"{FAKE_API_BASE_URL}/rest/api/3/issue/10001",
            "fields": {
                "summary": "Security vulnerability in auth module",
                "status": {"name": "Open"},
                "issuetype": {"name": "Bug"},
                "priority": {"name": "High"},
            },
        },
        "user": {
            "accountId": "bot-user-account-id",
            "displayName": "CognitivTrust Bot",
        },
    }


def make_jira_issue_updated_payload() -> Dict[str, Any]:
    return {
        "issue": {
            "id": "10001",
            "key": "SEC-42",
            "self": f"{FAKE_API_BASE_URL}/rest/api/3/issue/10001",
            "fields": {
                "summary": "Updated: Security vulnerability in auth module",
                "status": {"name": "In Progress"},
            },
        },
        "user": {"accountId": "bot-user-account-id", "displayName": "CognitivTrust Bot"},
        "changelog": {"items": [{"field": "status", "fromString": "Open", "toString": "In Progress"}]},
    }


def make_confluence_page_created_payload() -> Dict[str, Any]:
    return {
        "page": {
            "id": "123456",
            "title": "Security Incident Response Runbook",
            "_links": {"webui": f"{FAKE_SITE_URL}/wiki/spaces/SEC/pages/123456"},
        },
        "actor": {
            "accountId": "bot-user-account-id",
            "displayName": "CognitivTrust Bot",
        },
    }


def make_confluence_page_updated_payload() -> Dict[str, Any]:
    return {
        "page": {
            "id": "123456",
            "title": "Security Incident Response Runbook (v2)",
            "_links": {"webui": f"{FAKE_SITE_URL}/wiki/spaces/SEC/pages/123456"},
        },
        "actor": {"accountId": "bot-user-account-id", "displayName": "CognitivTrust Bot"},
        "version": {"number": 2},
    }


def make_forge_headers(
    event_type: str,
    fit_token: str = "fake.fit.token",
    system_token: str = FAKE_SYSTEM_TOKEN,
) -> Dict[str, str]:
    """Build HTTP headers as Forge would send them."""
    return {
        "authorization": f"Bearer {fit_token}",
        "x-forge-oauth-system": system_token,
        "x-forge-event-type": event_type,
        "content-type": "application/json",
    }
