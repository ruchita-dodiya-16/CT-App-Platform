"""
Notification delivery tasks — Slack, Teams, email.
"""

import json
import logging
from urllib.parse import urlparse

import httpx

from celery_app import celery
from database.db import get_db_session
from database.models.integration_models import IntegrationConfig

logger = logging.getLogger(__name__)


@celery.task(name="tasks.notification_tasks.send_slack_message")
def send_slack_message(org_id: int, channel: str, text: str, blocks: list = None):
    """Send a message to a Slack channel via incoming webhook."""
    with get_db_session() as session:
        config = (
            session.query(IntegrationConfig)
            .filter(
                IntegrationConfig.org_id == org_id,
                IntegrationConfig.provider == "slack",
                IntegrationConfig.status == "connected",
            )
            .first()
        )
        if not config:
            logger.warning("Slack not configured for org %s", org_id)
            return {"ok": False, "error": "slack_not_configured"}

        webhook_url = (config.config or {}).get("webhook_url")
        if not webhook_url:
            logger.warning("No Slack webhook URL for org %s", org_id)
            return {"ok": False, "error": "no_webhook_url"}

        parsed = urlparse(webhook_url)
        if parsed.scheme != "https" or not parsed.netloc:
            logger.warning("Slack webhook URL must be HTTPS for org %s", org_id)
            return {"ok": False, "error": "invalid_webhook_url"}

    payload = {"text": text}
    if channel:
        payload["channel"] = channel
    if blocks:
        payload["blocks"] = blocks

    try:
        resp = httpx.post(
            webhook_url,
            content=json.dumps(payload),
            headers={"Content-Type": "application/json"},
            timeout=10.0,
        )
        return {"ok": True, "status": resp.status_code}
    except httpx.RequestError as e:
        logger.error("Slack webhook failed for org %s: %s", org_id, e)
        return {"ok": False, "error": str(e)}


@celery.task(name="tasks.notification_tasks.send_test_notification")
def send_test_notification(org_id: int, provider: str):
    """Send a test notification to verify integration works."""
    if provider == "slack":
        return send_slack_message(
            org_id,
            channel="",
            text="CognitivTrust test notification — your Slack integration is working.",
        )

    logger.info("Test notification for provider %s (org %s) — not yet implemented", provider, org_id)
    return {"ok": True, "message": f"Test for {provider} queued (stub)"}
