"""
Lead capture endpoint — collects trial requests from the marketing website
and notifies the team via Slack webhook and/or email.
"""

import logging
import os

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, EmailStr

from shared.email import send_email

router = APIRouter(prefix="/leads", tags=["Leads"])
logger = logging.getLogger(__name__)


class LeadCreate(BaseModel):
    name: str
    email: EmailStr
    company: str
    use_case: str
    message: str | None = None


def _build_lead_html(lead: LeadCreate) -> str:
    """Build HTML email body for a lead notification."""
    td = 'style="padding:8px 12px"'
    lbl = 'style="padding:8px 12px;font-weight:600;color:#64748b"'
    alt = ' style="background:#f8fafc"'
    mailto = f'<a href="mailto:{lead.email}">{lead.email}</a>'
    msg_val = lead.message or "N/A"
    return (
        '<div style="font-family:sans-serif;'
        'max-width:600px;margin:0 auto;padding:24px">'
        '<h2 style="color:#7c3aed">New Lead Captured</h2>'
        '<table style="border-collapse:collapse;width:100%">'
        f"<tr><td {lbl}>Name</td>"
        f"<td {td}>{lead.name}</td></tr>"
        f"<tr{alt}><td {lbl}>Email</td>"
        f"<td {td}>{mailto}</td></tr>"
        f"<tr><td {lbl}>Company</td>"
        f"<td {td}>{lead.company}</td></tr>"
        f"<tr{alt}><td {lbl}>Use Case</td>"
        f"<td {td}>{lead.use_case}</td></tr>"
        f"<tr><td {lbl}>Message</td>"
        f"<td {td}>{msg_val}</td></tr>"
        "</table></div>"
    )


def _send_lead_email(lead: LeadCreate) -> None:
    """Send lead notification via SMTP. Skips if not configured."""
    notify_to = os.getenv("LEADS_NOTIFICATION_EMAIL", "")
    if not notify_to:
        logger.info(
            "Lead email skipped (LEADS_NOTIFICATION_EMAIL not set): %s <%s>",
            lead.name,
            lead.email,
        )
        return

    subject = f"New Lead: {lead.name} from {lead.company} ({lead.use_case})"
    body_text = (
        f"New Lead Captured\n"
        f"{'=' * 40}\n\n"
        f"Name:     {lead.name}\n"
        f"Email:    {lead.email}\n"
        f"Company:  {lead.company}\n"
        f"Use Case: {lead.use_case}\n"
        f"Message:  {lead.message or 'N/A'}\n"
    )

    recipients = [a.strip() for a in notify_to.split(",")]
    send_email(
        subject=subject,
        recipients=recipients,
        html=_build_lead_html(lead),
        text=body_text,
        reply_to=lead.email,
    )


async def _slack_via_bot(
    token: str,
    channel: str,
    text: str,
    lead: LeadCreate,
) -> bool:
    """Post lead to Slack via chat.postMessage (Bot Token)."""
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.post(
                "https://slack.com/api/chat.postMessage",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json={
                    "channel": channel,
                    "text": text,
                },
            )
            data = resp.json()
            if data.get("ok"):
                logger.info(
                    "Slack bot sent lead to %s for %s <%s>",
                    channel,
                    lead.name,
                    lead.email,
                )
                return True
            logger.warning(
                "Slack chat.postMessage error: %s",
                data.get("error"),
            )
    except Exception as exc:
        logger.exception("Slack bot notification failed: %s", exc)
    return False


async def _slack_via_webhook(
    webhook_url: str,
    text: str,
    lead: LeadCreate,
) -> bool:
    """Post lead to Slack via incoming webhook."""
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            resp = await c.post(webhook_url, json={"text": text})
            if resp.status_code == 200:
                logger.info(
                    "Slack webhook sent lead for %s <%s>",
                    lead.name,
                    lead.email,
                )
                return True
            logger.warning(
                "Slack webhook %s: %s",
                resp.status_code,
                resp.text[:200],
            )
    except Exception as exc:
        logger.exception("Slack webhook failed: %s", exc)
    return False


@router.post("")
async def capture_lead(lead: LeadCreate):
    """
    Capture a lead from the marketing website and notify via Slack and/or email.
    No authentication required — this is a public endpoint.
    """
    notified = False

    slack_text = (
        f"🎯 *New Lead Captured!*\n"
        f"*Name:* {lead.name}\n"
        f"*Email:* {lead.email}\n"
        f"*Company:* {lead.company}\n"
        f"*Use Case:* {lead.use_case}\n"
        f"*Message:* {lead.message or 'N/A'}"
    )

    bot_token = os.getenv("SLACK_BOT_TOKEN")
    leads_channel = os.getenv("SLACK_LEADS_CHANNEL", "")

    if bot_token and leads_channel:
        notified = await _slack_via_bot(bot_token, leads_channel, slack_text, lead)

    if not notified:
        webhook_url = os.getenv("SLACK_LEADS_WEBHOOK_URL")
        if webhook_url:
            notified = await _slack_via_webhook(webhook_url, slack_text, lead)

    try:
        _send_lead_email(lead)
        smtp_ok = os.getenv("SMTP_HOST") and os.getenv("LEADS_NOTIFICATION_EMAIL")
        if smtp_ok:
            notified = True
    except Exception as exc:
        logger.exception("Failed to send email for lead: %s", exc)

    if not notified:
        logger.warning(
            "Lead captured but NO notification channel "
            "configured: %s <%s> from %s — set "
            "SLACK_LEADS_WEBHOOK_URL or "
            "SMTP_HOST+LEADS_NOTIFICATION_EMAIL",
            lead.name,
            lead.email,
            lead.company,
        )

    return {
        "status": "success",
        "message": "Thank you! We'll be in touch soon.",
    }
