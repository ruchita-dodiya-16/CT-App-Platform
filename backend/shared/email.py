"""
Shared SMTP email sender used by leads notification and the daily digest
reporting pipeline.

Configuration is read from environment variables at call time (no
module-level state) so the same module works in the Celery worker and the
FastAPI process without re-import issues.

Environment variables
---------------------
SMTP_HOST    — required; SMTP server hostname
SMTP_PORT    — optional, default 587
SMTP_USER    — optional; login username
SMTP_PASS    — optional; login password
SMTP_FROM    — optional, falls back to SMTP_USER
SMTP_TLS     — optional, default "true"; set "false" for unencrypted port 25
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Sequence

logger = logging.getLogger(__name__)


def send_email(
    *,
    subject: str,
    recipients: Sequence[str],
    html: str | None = None,
    text: str | None = None,
    reply_to: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> bool:
    """Send a multipart/alternative email via SMTP.

    Returns True when the message was accepted by the relay, False when
    SMTP is not configured or the send fails (exception is logged but
    suppressed so callers do not need to handle it).

    At least one of ``html`` or ``text`` must be provided.
    """
    smtp_host = os.getenv("SMTP_HOST", "")
    smtp_from = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER", "")

    if not smtp_host or not smtp_from or not recipients:
        logger.info(
            "Email skipped (SMTP not configured) subject=%r recipients=%r",
            subject,
            list(recipients),
        )
        return False

    if not html and not text:
        raise ValueError("send_email: at least one of html or text is required")

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", smtp_from)
    smtp_pass = os.getenv("SMTP_PASS", "")
    use_tls = os.getenv("SMTP_TLS", "true").lower() in ("1", "true", "yes")

    to_header = ", ".join(recipients)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_header
    if reply_to:
        msg["Reply-To"] = reply_to
    for key, val in (extra_headers or {}).items():
        msg[key] = val

    if text:
        msg.attach(MIMEText(text, "plain", "utf-8"))
    if html:
        msg.attach(MIMEText(html, "html", "utf-8"))

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as srv:
                if smtp_pass:
                    srv.login(smtp_user, smtp_pass)
                srv.sendmail(smtp_from, list(recipients), msg.as_string())
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as srv:
                if use_tls:
                    srv.starttls()
                if smtp_pass:
                    srv.login(smtp_user, smtp_pass)
                srv.sendmail(smtp_from, list(recipients), msg.as_string())

        logger.info(
            "Email sent subject=%r to=%r",
            subject,
            to_header,
        )
        return True

    except Exception:
        logger.exception("Failed to send email subject=%r", subject)
        return False
