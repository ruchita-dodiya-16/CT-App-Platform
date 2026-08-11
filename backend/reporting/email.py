"""
Reporting email renderer — renders the Jinja2 templates and dispatches via
the shared SMTP helper.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from core.config import get_settings
from shared.email import send_email

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"

_jinja_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "j2"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_and_send(payload: object) -> tuple[str, str]:
    """Render both templates, send the digest email, and return (html, text).

    The *payload* object is passed as-is to the template context under the
    ``payload`` key so templates access ``payload.report_date``,
    ``payload.sentry``, etc.
    """
    html = _jinja_env.get_template("daily_digest.html.j2").render(payload=payload)
    text = _jinja_env.get_template("daily_digest.txt.j2").render(payload=payload)

    settings = get_settings()
    recipients_raw = settings.DAILY_DIGEST_RECIPIENTS or os.getenv("SMTP_FROM", "")
    recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]

    if not recipients:
        logger.warning("reporting/email: no recipients configured (DAILY_DIGEST_RECIPIENTS is empty)")
        return html, text

    report_date = getattr(payload, "report_date", "")
    environment = getattr(payload, "environment", "")
    env_label = f" [{environment.upper()}]" if environment else ""
    subject = f"[CognitivTrust] Daily Digest{env_label} — {report_date}"

    send_email(
        subject=subject,
        recipients=recipients,
        html=html,
        text=text,
    )
    return html, text
