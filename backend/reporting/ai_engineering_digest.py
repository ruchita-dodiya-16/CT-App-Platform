"""AI Engineering Digest Report Builder (Phase 3).

Builds weekly and monthly AI engineering metric reports and delivers them
via Slack and email.

Weekly digest:
- Top 5 metrics with week-over-week delta
- Top 3 waste patterns
- Top 3 recommendations
- AI code ratio trend
- Pre-PR vs Post-PR efficiency

Monthly executive report:
- Full 14-category metrics suite
- Team comparisons
- Budget vs actual spend
- ROI calculation
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

_logger = logging.getLogger(__name__)

_TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")


def _get_jinja_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(_TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "j2"]),
    )


def _compute_delta(current: float, previous: float) -> Dict[str, Any]:
    """Compute week-over-week delta with direction arrow."""
    if previous == 0:
        return {"value": current, "delta_pct": None, "arrow": "→"}
    delta_pct = ((current - previous) / abs(previous)) * 100
    arrow = "↑" if delta_pct > 0 else ("↓" if delta_pct < 0 else "→")
    return {"value": current, "delta_pct": round(delta_pct, 1), "arrow": arrow}


def build_weekly_digest(
    db,
    org_id: int,
    period_end: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Build the weekly digest data bundle for an org.

    Computes current week vs prior week metrics, waste patterns,
    recommendations, and AI code ratio trend.

    Returns a dict that is both the email template context and the Slack payload.
    """
    from datetime import timedelta

    now = period_end or datetime.now(timezone.utc)
    week_start = now - timedelta(days=7)
    prev_week_start = week_start - timedelta(days=7)

    # Import inline to avoid circular imports
    from services.metrics.engineering_metrics import (
        compute_acceptance_rate,
        compute_code_turnover,
        compute_impact_insights,
        compute_spend_insights,
    )
    from services.metrics.recommendation_agent import generate_recommendations
    from services.metrics.report_narrative_agent import generate_narrative
    from services.metrics.waste_detection import run_waste_scan

    # Current week metrics
    impact_cur = compute_impact_insights(db, org_id, week_start, now)
    spend_cur = compute_spend_insights(db, org_id, week_start, now)
    accept_cur = compute_acceptance_rate(db, org_id, week_start, now)
    turnover_cur = compute_code_turnover(db, org_id, week_start, now)

    # Prior week metrics for delta
    impact_prev = compute_impact_insights(db, org_id, prev_week_start, week_start)
    spend_prev = compute_spend_insights(db, org_id, prev_week_start, week_start)
    accept_prev = compute_acceptance_rate(db, org_id, prev_week_start, week_start)

    # Waste patterns
    waste_patterns_raw = run_waste_scan(db, org_id, week_start, now)
    waste_patterns = sorted(
        [p.to_dict() if hasattr(p, "to_dict") else p for p in waste_patterns_raw],
        key=lambda p: p.get("estimated_waste_usd", 0),
        reverse=True,
    )[:3]

    total_waste = sum(p.get("estimated_waste_usd", 0) for p in waste_patterns_raw)

    # Recommendations
    all_patterns_dicts = [p.to_dict() if hasattr(p, "to_dict") else p for p in waste_patterns_raw]
    recommendations = generate_recommendations(all_patterns_dicts)[:3]

    # AI code ratio
    ai_code_ratio = accept_cur.get("ai_ratio", impact_cur.get("agent_contribution_pct", 0.0))

    # Top 5 metrics with deltas
    top_metrics = [
        {
            "name": "Total AI Traces",
            **_compute_delta(
                impact_cur.get("total_traces", 0),
                impact_prev.get("total_traces", 0),
            ),
        },
        {
            "name": "AI-Assisted PRs",
            **_compute_delta(
                impact_cur.get("prs_ai_assisted", 0),
                impact_prev.get("prs_ai_assisted", 0),
            ),
        },
        {
            "name": "Total Spend (USD)",
            **_compute_delta(
                spend_cur.get("total_cost_usd", 0.0),
                spend_prev.get("total_cost_usd", 0.0),
            ),
        },
        {
            "name": "Acceptance Rate",
            **_compute_delta(
                accept_cur.get("ide_acceptance_rate", 0.0),
                accept_prev.get("ide_acceptance_rate", 0.0),
            ),
        },
        {
            "name": "AI Code Survival 30d",
            **_compute_delta(
                turnover_cur.get("ai_code_survival", {}).get("30d", {}).get("rate", 0.0),
                0.0,
            ),
        },
    ]

    metric_data = {
        "impact": impact_cur,
        "spend": spend_cur,
        "acceptance": accept_cur,
        "waste": {"patterns": waste_patterns, "total_estimated_waste_usd": total_waste},
        "period": f"{week_start.strftime('%b %d')} – {now.strftime('%b %d, %Y')}",
        "top_recommendation": recommendations[0]["recommendation"] if recommendations else "",
    }
    narrative_result = generate_narrative(metric_data)

    bundle = {
        "org_id": org_id,
        "period_start": week_start,
        "period_end": now,
        "period_label": f"{week_start.strftime('%b %d')} – {now.strftime('%b %d, %Y')}",
        "report_type": "weekly",
        "top_metrics": top_metrics,
        "waste_patterns": waste_patterns,
        "recommendations": recommendations,
        "ai_code_ratio": round(ai_code_ratio * 100, 1),
        "total_waste_usd": round(total_waste, 2),
        "narrative": narrative_result["narrative"],
        "narrative_source": narrative_result["source"],
    }
    return bundle


def build_monthly_report(
    db,
    org_id: int,
    period_end: Optional[datetime] = None,
    hourly_rate: float = 150.0,
) -> Dict[str, Any]:
    """Build the monthly executive report data bundle.

    Includes full 14-category metrics, team comparisons, budget vs actual
    spend, and ROI calculation.
    """
    now = period_end or datetime.now(timezone.utc)
    month_start = now - timedelta(days=30)

    from services.metrics.engineering_metrics import compute_all_metrics

    all_metrics = compute_all_metrics(db, org_id, month_start, now)

    spend_usd = all_metrics.get("spend", {}).get("total_cost_usd", 0.0)
    total_traces = all_metrics.get("impact", {}).get("total_traces", 0)
    # Rough estimate: each trace saves ~5 min of dev time
    time_saved_hours = (total_traces * 5) / 60
    roi = ((time_saved_hours * hourly_rate) - spend_usd) / max(spend_usd, 0.01)

    return {
        "org_id": org_id,
        "period_start": month_start,
        "period_end": now,
        "period_label": f"{month_start.strftime('%B %Y')}",
        "report_type": "monthly",
        "all_metrics": all_metrics,
        "spend_usd": round(spend_usd, 2),
        "time_saved_hours": round(time_saved_hours, 1),
        "roi": round(roi, 2),
        "hourly_rate": hourly_rate,
    }


def render_html_digest(bundle: Dict[str, Any]) -> str:
    """Render the digest bundle as an HTML email."""
    env = _get_jinja_env()
    try:
        template = env.get_template("ai_engineering_digest.html.j2")
        return template.render(**bundle)
    except Exception as exc:
        _logger.warning("render_html_digest: template render failed: %s", exc)
        return _fallback_html(bundle)


def _fallback_html(bundle: Dict[str, Any]) -> str:
    """Minimal fallback HTML when template is unavailable."""
    lines = [
        "<html><body>",
        f"<h1>AI Engineering Digest – {bundle.get('period_label', '')}</h1>",
        f"<p>{bundle.get('narrative', '')}</p>",
        "</body></html>",
    ]
    return "\n".join(lines)


def deliver_digest(
    bundle: Dict[str, Any],
    slack_webhook_url: Optional[str] = None,
    email_recipients: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Deliver the digest via Slack and/or email.

    Returns dict with delivery status for each channel.
    """
    results: Dict[str, Any] = {}

    if slack_webhook_url:
        results["slack"] = _deliver_slack(bundle, slack_webhook_url)

    if email_recipients:
        results["email"] = _deliver_email(bundle, email_recipients)

    _logger.info(
        "report.digest.sent org_id=%s channel=%s metric_count=%d narrative_included=%s",
        bundle.get("org_id"),
        ",".join(results.keys()),
        len(bundle.get("top_metrics", [])),
        bool(bundle.get("narrative")),
    )
    return results


def _deliver_slack(bundle: Dict[str, Any], webhook_url: str) -> Dict[str, Any]:
    """Send a Slack message with the digest summary."""
    try:
        import json
        import urllib.request

        period = bundle.get("period_label", "")
        narrative = bundle.get("narrative", "")[:500]
        waste = bundle.get("total_waste_usd", 0)
        metrics_text = "\n".join(
            f"• {m['name']}: {m['value']} {m.get('arrow', '')} ({m.get('delta_pct', 'N/A')}%)"
            for m in bundle.get("top_metrics", [])[:5]
        )

        payload = {
            "text": f"*AI Engineering Digest – {period}*",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": f"AI Engineering Digest – {period}"},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": narrative},
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"*Top Metrics*\n{metrics_text}"},
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*Estimated Waste*: ${waste:.2f}",
                    },
                },
            ],
        }

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(webhook_url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:  # nosec B310
            return {"ok": resp.status == 200}

    except Exception as exc:
        _logger.warning("_deliver_slack: failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _deliver_email(bundle: Dict[str, Any], recipients: List[str]) -> Dict[str, Any]:
    """Send HTML digest email via shared SMTP sender."""
    try:
        from shared.email import send_email

        html = render_html_digest(bundle)
        period = bundle.get("period_label", "")
        ok = send_email(
            subject=f"AI Engineering Digest – {period}",
            recipients=recipients,
            html=html,
        )
        return {"ok": ok, "recipients": len(recipients)}
    except Exception as exc:
        _logger.warning("_deliver_email: failed: %s", exc)
        return {"ok": False, "error": str(exc)}
