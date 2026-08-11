"""
Report storage — persists rendered HTML reports.

Development: saved to ``volumes/reports/daily/{date}.html`` relative to
the project root (mounted as a Docker volume).

Production: uploaded to S3 at ``{REPORTS_BUCKET}/daily/{date}.html``
when REPORTS_BUCKET is set.

A ``daily_reports`` DB record is written in both cases via a best-effort
upsert so the admin UI can list historical reports.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

_LOCAL_REPORTS_ROOT = Path("/app/reports/daily")


async def persist_report(
    report_date: date,
    html: str,
    payload: object,
) -> str | None:
    """Persist the rendered report and return the artefact URL/path."""
    bucket = os.getenv("REPORTS_BUCKET", "")
    if bucket:
        return await _persist_s3(bucket, report_date, html, payload)
    return await _persist_local(report_date, html, payload)


async def _persist_local(
    report_date: date,
    html: str,
    payload: object,
) -> str:
    dest = _LOCAL_REPORTS_ROOT / f"{report_date}.html"
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf-8")
        logger.info("report saved to %s", dest)
    except Exception:
        logger.exception("failed to save report locally")
        return ""

    _upsert_db_record(report_date, str(dest), payload)
    return str(dest)


async def _persist_s3(
    bucket: str,
    report_date: date,
    html: str,
    payload: object,
) -> str | None:
    key = f"daily/{report_date}.html"
    try:
        import boto3  # type: ignore[import]

        s3 = boto3.client("s3")
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=html.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
        )
        url = f"s3://{bucket}/{key}"
        logger.info("report uploaded to %s", url)
    except Exception:
        logger.exception("failed to upload report to S3")
        return None

    _upsert_db_record(report_date, f"s3://{bucket}/{key}", payload)
    return f"s3://{bucket}/{key}"


def _upsert_db_record(
    report_date: date,
    artifact_url: str,
    payload: object,
) -> None:
    """Best-effort write to daily_reports table (fails silently)."""
    try:
        from sqlalchemy import text

        from database.db import SessionLocal

        try:
            from dataclasses import is_dataclass as _is_dataclass

            if _is_dataclass(payload) and not isinstance(payload, type):
                raw = asdict(payload)  # type: ignore[call-overload]
            elif isinstance(payload, dict):
                raw = payload
            else:
                raw = {}
                logger.warning(
                    "_upsert_db_record: payload type %s is not a dataclass or dict — using empty metrics",
                    type(payload).__name__,
                )
            metrics_json = json.dumps(
                {k: v for k, v in raw.items() if k != "correlations"},
                default=str,
            )
        except Exception as _exc:
            logger.warning("_upsert_db_record: could not serialize payload: %s", _exc)
            metrics_json = "{}"

        session = SessionLocal()
        try:
            session.execute(
                text(
                    """
                    INSERT INTO daily_reports
                        (report_date, generated_at, metrics_json, artifact_url)
                    VALUES
                        (:report_date, NOW(), :metrics_json, :artifact_url)
                    ON CONFLICT (report_date)
                    DO UPDATE SET
                        generated_at  = EXCLUDED.generated_at,
                        metrics_json  = EXCLUDED.metrics_json,
                        artifact_url  = EXCLUDED.artifact_url
                    """
                ),
                {
                    "report_date": report_date,
                    "metrics_json": metrics_json,
                    "artifact_url": artifact_url,
                },
            )
            session.commit()
        finally:
            session.close()
    except Exception as exc:
        logger.exception(
            "storage: failed to upsert daily_reports record for %s: %s",
            report_date,
            exc,
        )
