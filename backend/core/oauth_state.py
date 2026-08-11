"""
core/oauth_state.py — Signed OAuth state helpers.

Replaces per-handler session writes during OAuth initiation.
A single ``state`` JWT travels through the provider round-trip and
tells the unified callback which flow to execute (auth vs. integration)
and what context to use (org_id, user_id, redirect_uri, …).

Signing uses the application-level JWT_SECRET / JWT_ALGORITHM so no
additional key-management is needed.

Flows
-----
flow="auth"
    Produced by  GET /v1/auth/oauth/{provider}/login
    Consumed by  GET /v1/auth/oauth/{provider}/callback (existing auth path)

flow="integration"
    Produced by  GET /v1/plugins/{plugin_id}/oauth/install
    Consumed by  GET /v1/auth/oauth/{provider}/callback → delegates to
                 the plugin integration handler (logic stays in plugins.py)
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt

from core.constants import JWT_ALGORITHM, JWT_SECRET

# OAuth round-trips should complete well within 5 minutes.
STATE_TTL_SECONDS = 300


def encode_oauth_state(
    *,
    flow: str,
    provider: str,
    redirect_uri: str,
    # auth-flow context
    mode: Optional[str] = None,
    user_id: Optional[int] = None,
    # integration-flow context
    org_id: Optional[int] = None,
    plugin_id: Optional[str] = None,
    # extra pass-through fields (reserved for future use)
    extra: Optional[dict[str, Any]] = None,
) -> str:
    """Build and sign an OAuth state JWT.

    Parameters
    ----------
    flow:
        ``"auth"`` — login / account-linking flow.
        ``"integration"`` — plugin connection flow.
    provider:
        OAuth provider name (e.g. ``"github"``).  Stored inside the
        state so the callback can double-check it hasn't been swapped.
    redirect_uri:
        Frontend URL to redirect to after the callback completes.
    mode:
        Auth-flow only.  ``"login"`` or ``"link"``.
    user_id:
        Auth-flow, link mode only.  The authenticated user being linked.
    org_id:
        Integration-flow only.  Organisation the plugin will be connected to.
    plugin_id:
        Integration-flow only.  Plugin identifier (e.g. ``"github"``).
    extra:
        Optional dict of additional fields merged into the payload.
    """
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "flow": flow,
        "provider": provider,
        "redirect_uri": redirect_uri,
        "nonce": secrets.token_urlsafe(16),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=STATE_TTL_SECONDS)).timestamp()),
    }

    if mode is not None:
        payload["mode"] = mode
    if user_id is not None:
        payload["user_id"] = user_id
    if org_id is not None:
        payload["org_id"] = org_id
    if plugin_id is not None:
        payload["plugin_id"] = plugin_id
    if extra:
        payload.update(extra)

    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_oauth_state(state_token: str) -> dict[str, Any]:
    """Decode and verify a signed OAuth state JWT.

    Raises
    ------
    jwt.ExpiredSignatureError
        When the 5-minute window has passed.
    jwt.InvalidTokenError
        On any signature / format error.
    """
    return jwt.decode(state_token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
