"""Atlassian GDPR / Personal Data Reporting compliance.

The Atlassian Personal Data Reporting API for OAuth 2.0 (3LO) apps requires
that our app periodically calls:

    POST https://api.atlassian.com/app/report-accounts/

with all Atlassian accountIds we store personal data for. Atlassian responds
indicating which accounts need to be erased ("closed") or refreshed ("updated").

This module provides:

  1. Inbound signed-JWT endpoints (Atlassian → our app):
       GET  /v1/atlassian/personal-data-report  — report data for a specific account
       DELETE /v1/atlassian/personal-data-report — erase data for a specific account
     These are protected by verifying a HS256 JWT signed with JIRA_CLIENT_SECRET.
     The JWT sub claim contains the Atlassian accountId being queried.

  2. Outbound reporting cycle (our app → Atlassian):
       POST /v1/atlassian/gdpr/run-report  — admin-triggered poll
     Calls the Atlassian Personal Data Reporting API for all stored accountIds,
     handles "closed" (erase) and "updated" (refresh) responses.

  3. Internal admin inspection/erasure:
       GET  /v1/atlassian/gdpr/personal-data/{account_id}
       DELETE /v1/atlassian/gdpr/personal-data/{account_id}

What personal data we store (in plugin_configs.provider_data.connected_user):
  - accountId      — Atlassian account ID of the connecting user
  - displayName    — display name at time of connection
  - email          — email at time of connection
  - access_token   — OAuth access token (encrypted at rest)
  - refresh_token  — OAuth refresh token (encrypted at rest)

References:
  https://developer.atlassian.com/cloud/jira/service-desk/user-privacy-developer-guide/
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
import jwt  # PyJWT
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import get_settings
from database.db import get_db_session
from database.models.plugin_config_models import PluginConfig
from services.rbac import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/atlassian", tags=["Atlassian GDPR"])

ATLASSIAN_REPORT_URL = "https://api.atlassian.com/app/report-accounts/"

# Plugin IDs that may store Atlassian personal data
ATLASSIAN_PLUGINS = ("jira", "confluence")


# ── JWT helpers ───────────────────────────────────────────────────────────────


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid Authorization header — expected 'Bearer <jwt>'",
        )
    return auth[len("Bearer ") :].strip()


def _verify_atlassian_jwt(token: str) -> dict:
    """Verify a JWT issued by Atlassian for Personal Data Reporting.

    Atlassian signs the JWT with JIRA_CLIENT_SECRET using HS256.
    Expected claims:
      iss  — our JIRA_CLIENT_ID
      sub  — the Atlassian accountId being queried
      exp  — expiry timestamp (must be in the future)
    """
    settings = get_settings()
    client_secret = settings.JIRA_CLIENT_SECRET
    client_id = settings.JIRA_CLIENT_ID
    if not client_secret:
        raise HTTPException(
            status_code=500,
            detail="JIRA_CLIENT_SECRET not configured — cannot verify Atlassian JWT",
        )
    try:
        payload = jwt.decode(
            token,
            client_secret,
            algorithms=["HS256"],
            # Audience verification is skipped here because Atlassian may set
            # aud to our app URL which varies by environment. We verify iss manually.
            options={"verify_aud": False},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Atlassian JWT has expired")
    except jwt.InvalidSignatureError:
        raise HTTPException(status_code=401, detail="Atlassian JWT signature is invalid")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid Atlassian JWT: {exc}")

    if payload.get("iss") != client_id:
        raise HTTPException(
            status_code=401,
            detail=f"JWT issuer mismatch: expected '{client_id}', got '{payload.get('iss')}'",
        )

    account_id: str = payload.get("sub", "")
    if not account_id:
        raise HTTPException(status_code=400, detail="JWT missing 'sub' claim (accountId)")

    return payload


# ── Database helpers ──────────────────────────────────────────────────────────


def _find_connections_for_account(session: Session, account_id: str) -> list[PluginConfig]:
    """Return all Jira/Confluence plugin_configs that store personal data for this account."""
    rows = session.scalars(select(PluginConfig).where(PluginConfig.plugin_id.in_(ATLASSIAN_PLUGINS))).all()

    return [row for row in rows if (row.provider_data or {}).get("connected_user", {}).get("account_id") == account_id]


def _build_report_entries(rows: list[PluginConfig], account_id: str) -> list[dict[str, Any]]:
    """Build Atlassian-format personal data report entries."""
    entries: list[dict[str, Any]] = []

    for row in rows:
        pd = row.provider_data or {}
        connected_user = pd.get("connected_user", {})

        personal_data: list[dict[str, str]] = [
            {"dataType": "accountId", "value": account_id},
        ]
        if connected_user.get("display_name"):
            personal_data.append({"dataType": "displayName", "value": connected_user["display_name"]})
        if connected_user.get("email"):
            personal_data.append({"dataType": "email", "value": connected_user["email"]})
        if row.access_token:
            personal_data.append({"dataType": "accessToken", "value": "[REDACTED — stored encrypted at rest]"})
        if row.refresh_token:
            personal_data.append({"dataType": "refreshToken", "value": "[REDACTED — stored encrypted at rest]"})

        deployment = pd.get("deployment_type", "cloud")
        site = pd.get("site_name") or pd.get("instance_url") or row.integration_identifier or ""

        entries.append(
            {
                "entityType": f"{row.plugin_id.title()} OAuth Connection",
                "entityId": f"org_{row.org_id}_{row.plugin_id}_{deployment}",
                "personalData": personal_data,
                "metadata": {
                    "plugin": row.plugin_id,
                    "org_id": row.org_id,
                    "deployment_type": deployment,
                    "site": site,
                    "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                    "status": row.status,
                },
            }
        )

    return entries


def _anonymize_rows(session: Session, rows: list[PluginConfig]) -> int:
    """Anonymize all personal data fields for the given rows, in-place."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    count = 0
    for row in rows:
        pd = dict(row.provider_data or {})
        pd["connected_user"] = {
            "account_id": "[ANONYMIZED]",
            "display_name": "[ANONYMIZED]",
            "email": "[ANONYMIZED]",
            "anonymized_at": now.isoformat(),
        }
        row.provider_data = pd
        row.access_token = None
        row.refresh_token = None
        count += 1
    if count:
        session.flush()
    return count


# ── Inbound endpoints (Atlassian → our app) ───────────────────────────────────


@router.get(
    "/personal-data-report",
    summary="Personal data report — Atlassian GDPR endpoint",
    description=(
        "Returns the personal data we store for the Atlassian account identified in the "
        "Bearer JWT. The JWT must be signed with HS256 using JIRA_CLIENT_SECRET, with 'iss' "
        "equal to JIRA_CLIENT_ID and 'sub' equal to the accountId being queried."
    ),
)
async def personal_data_report(request: Request) -> JSONResponse:
    token = _extract_bearer(request)
    payload = _verify_atlassian_jwt(token)
    account_id: str = payload["sub"]

    with get_db_session() as session:
        rows = _find_connections_for_account(session, account_id)
        entries = _build_report_entries(rows, account_id)

    logger.info(
        "atlassian_gdpr.inbound_report",
        extra={"account_id": account_id, "entries": len(entries)},
    )
    return JSONResponse(
        content={"type": "personal-data-report", "report": entries},
        media_type="application/json",
    )


@router.delete(
    "/personal-data-report",
    summary="Erase personal data — Atlassian GDPR Right to Erasure endpoint",
    description=(
        "Anonymizes all personal data we hold for the Atlassian account identified in the "
        "Bearer JWT (GDPR Article 17 — Right to Erasure). The JWT must be signed with HS256 "
        "using JIRA_CLIENT_SECRET."
    ),
)
async def delete_personal_data(request: Request) -> JSONResponse:
    token = _extract_bearer(request)
    payload = _verify_atlassian_jwt(token)
    account_id: str = payload["sub"]

    with get_db_session() as session:
        rows = _find_connections_for_account(session, account_id)
        count = _anonymize_rows(session, rows)

    logger.info(
        "atlassian_gdpr.inbound_deletion",
        extra={"account_id": account_id, "connections_anonymized": count},
    )
    return JSONResponse(
        content={
            "status": "deleted",
            "account_id": account_id,
            "connections_anonymized": count,
        },
        media_type="application/json",
    )


# ── Outbound reporting cycle (our app → Atlassian) ────────────────────────────


class RunReportRequest(BaseModel):
    """Body for the admin-triggered outbound GDPR report."""

    access_token: str
    """OAuth 2.0 bearer token from the Atlassian account that owns the OAuth app.

    This token is used to authenticate the POST to https://api.atlassian.com/app/report-accounts/.
    It must belong to the account that created the Atlassian OAuth app, NOT to an end-user
    org connection.
    """


@router.post(
    "/gdpr/run-report",
    summary="Run outbound Atlassian Personal Data report cycle (admin only)",
    description=(
        "Collects all stored Atlassian accountIds (from Jira and Confluence plugin connections), "
        "batches them into groups of ≤90, and calls POST https://api.atlassian.com/app/report-accounts/ "
        "for each batch. Handles 'closed' responses by anonymizing the stored personal data, and "
        "logs 'updated' responses. Per Atlassian requirements this should run every 7 days."
    ),
)
async def run_personal_data_report(
    body: RunReportRequest,
    current_user: dict = Depends(get_current_user),
) -> JSONResponse:
    # 1. Collect all unique accountIds we store, with their last-updated timestamp.
    account_map: dict[str, datetime] = {}

    with get_db_session() as session:
        rows = session.scalars(
            select(PluginConfig).where(
                PluginConfig.plugin_id.in_(ATLASSIAN_PLUGINS),
                PluginConfig.status == "connected",
            )
        ).all()

        for row in rows:
            pd = row.provider_data or {}
            acct_id: str = pd.get("connected_user", {}).get("account_id", "")
            if not acct_id or acct_id in ("[ANONYMIZED]", "unknown", ""):
                continue
            updated_at = row.connected_at or row.created_at or datetime.now(timezone.utc)
            # Keep the earliest-known date for each account (most conservative staleness)
            if acct_id not in account_map or updated_at < account_map[acct_id]:
                account_map[acct_id] = updated_at

    if not account_map:
        return JSONResponse(
            content={"status": "ok", "accounts_reported": 0, "actions": []},
            media_type="application/json",
        )

    accounts_payload = [
        {
            "accountId": aid,
            "updatedAt": dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        }
        for aid, dt in account_map.items()
    ]

    BATCH_SIZE = 90  # Atlassian hard limit per request
    all_actions: list[dict] = []
    accounts_to_erase: list[str] = []

    headers = {
        "Authorization": f"Bearer {body.access_token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    # 2. Call Atlassian's reporting API in batches.
    async with httpx.AsyncClient(timeout=30) as client:
        for i in range(0, len(accounts_payload), BATCH_SIZE):
            batch = accounts_payload[i : i + BATCH_SIZE]
            resp = await client.post(
                ATLASSIAN_REPORT_URL,
                json={"accounts": batch},
                headers=headers,
            )

            if resp.status_code == 204:
                # No action required for this batch — all good
                continue
            if resp.status_code == 200:
                data = resp.json()
                for acct in data.get("accounts", []):
                    all_actions.append(acct)
                    if acct.get("status") == "closed":
                        accounts_to_erase.append(acct["accountId"])
                    elif acct.get("status") == "updated":
                        logger.info(
                            "atlassian_gdpr.account_data_stale",
                            extra={"account_id": acct["accountId"]},
                        )
            else:
                logger.error(
                    "atlassian_gdpr.report_api_error",
                    extra={"status": resp.status_code, "body": resp.text[:500]},
                )
                resp.raise_for_status()

    # 3. Erase personal data for accounts marked as "closed".
    erased_count = 0
    if accounts_to_erase:
        with get_db_session() as session:
            for acct_id in accounts_to_erase:
                rows_to_erase = _find_connections_for_account(session, acct_id)
                erased_count += _anonymize_rows(session, rows_to_erase)
                logger.info(
                    "atlassian_gdpr.account_erased",
                    extra={"account_id": acct_id},
                )

    return JSONResponse(
        content={
            "status": "ok",
            "accounts_reported": len(accounts_payload),
            "actions": all_actions,
            "erased_connections": erased_count,
        },
        media_type="application/json",
    )


# ── Internal admin endpoints (our admin → our app) ────────────────────────────


@router.get(
    "/gdpr/personal-data/{account_id}",
    summary="Inspect personal data for an Atlassian account (admin only)",
    description=(
        "Returns all personal data we store for a given Atlassian accountId. "
        "Requires authentication via our own platform JWT. Useful for GDPR support requests."
    ),
)
async def inspect_personal_data(
    account_id: str,
    current_user: dict = Depends(get_current_user),
) -> JSONResponse:
    with get_db_session() as session:
        rows = _find_connections_for_account(session, account_id)
        entries = _build_report_entries(rows, account_id)

    return JSONResponse(
        content={"type": "personal-data-report", "report": entries},
        media_type="application/json",
    )


@router.delete(
    "/gdpr/personal-data/{account_id}",
    summary="Erase personal data for an Atlassian account (admin only)",
    description=(
        "Anonymizes all personal data we store for a given Atlassian accountId. "
        "Requires authentication via our own platform JWT."
    ),
)
async def erase_personal_data_admin(
    account_id: str,
    current_user: dict = Depends(get_current_user),
) -> JSONResponse:
    with get_db_session() as session:
        rows = _find_connections_for_account(session, account_id)
        count = _anonymize_rows(session, rows)

    logger.info(
        "atlassian_gdpr.admin_erasure",
        extra={"account_id": account_id, "connections_anonymized": count},
    )
    return JSONResponse(
        content={
            "status": "deleted",
            "account_id": account_id,
            "connections_anonymized": count,
        },
        media_type="application/json",
    )
