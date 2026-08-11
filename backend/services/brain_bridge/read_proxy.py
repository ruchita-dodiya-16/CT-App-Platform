"""Read-path proxy: platform UI ↔ brain-api user-facing v2 routes.

This is the synchronous counterpart to the asynchronous ingest bridge in
``service.py``. The ingest bridge writes events into brain-api with a
service identity. This module exposes brain-api's *read* endpoints
(``/v2/changes``, ``/v2/projects/{id}/readiness``, …) to the platform's
authenticated browser users, with three responsibilities:

1. Authenticate the platform user (handled upstream by ``get_current_user``).
2. Stamp a Brain access context scoped to that user's ``org_id`` /
   ``role`` so brain-api enforces tenant isolation independently of any
   platform-side check (defence in depth).
3. Forward the request body + query string to brain-api with strict
   header sanitisation (no token smuggling, no host/auth header leakage)
   and faithfully relay the response back.

The platform JWT cannot be forwarded directly because brain-api validates
against ``BRAIN_JWT_SECRET`` with audience ``cognitivtrust-platform`` and
expects a precise claim shape (``sub``, ``org_id``, ``role`` — see
``brain_api.auth.jwt.JWTClaims``). The platform JWT is signed with a
different secret (``JWT_SECRET``) and carries platform-specific claims
(``user_id``, ``org_role``, etc.). Translating between the two is exactly
this module's job.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from typing import Any, Mapping
from urllib.parse import urlparse

import httpx
import jwt
from fastapi import HTTPException, Request, Response, status

from core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_PRODUCTION_ENVS = {"production", "prod", "staging", "stage"}
_PLATFORM_ADMIN_ROLES = frozenset({"CTAdmin", "CTSales", "CTSupport"})

# Headers we forward from the platform request to brain-api. Keep this
# list minimal: anything not listed here is dropped to prevent header
# smuggling (Authorization, Cookie, Host, X-Forwarded-*, etc.).
_FORWARDED_REQUEST_HEADERS = frozenset(
    {
        "accept",
        "accept-language",
        "content-type",
        "x-request-id",
    }
)

# Headers we strip from brain-api's response before returning to the
# browser. ``Content-Length`` is recomputed by the framework; the rest
# are hop-by-hop and would confuse the platform's nginx. ``Set-Cookie``
# is dropped defensively — brain-api should never mint cookies on the
# platform's domain, but if it ever did they would land scoped to the
# platform host and bypass our auth boundary.
_STRIPPED_RESPONSE_HEADERS = frozenset(
    {
        "content-encoding",
        "content-length",
        "transfer-encoding",
        "connection",
        "keep-alive",
        "set-cookie",
    }
)


# ── Environment / TLS policy ──────────────────────────────────────────


def _is_production_like_environment() -> bool:
    """Mirror the ingest bridge's environment-detection helper.

    We keep a local copy rather than importing from ``service.py`` so the
    read path has no transitive dependency on the outbox / database stack.
    """
    candidates = (
        os.getenv("ENV", ""),
        os.getenv("ENVIRONMENT", ""),
        os.getenv("APP_ENV", ""),
        os.getenv("SENTRY_ENVIRONMENT", ""),
    )
    return any(c.strip().lower() in _PRODUCTION_ENVS for c in candidates)


def _validate_target_url(settings: Settings) -> None:
    """Refuse to start a request if the configured target is unsafe.

    In staging/prod we require HTTPS and certificate verification. Local
    development can opt out via ``BRAIN_API_REQUIRE_HTTPS_IN_PROD=false``,
    but the default is to fail closed.
    """
    scheme = urlparse(settings.BRAIN_API_URL).scheme.lower()
    production_like = _is_production_like_environment()
    if production_like and settings.BRAIN_API_REQUIRE_HTTPS_IN_PROD and scheme != "https":
        raise RuntimeError(
            "BRAIN_API_URL must use https in staging/production environments"
        )
    if production_like and not settings.BRAIN_API_VERIFY_TLS:
        raise RuntimeError(
            "BRAIN_API_VERIFY_TLS cannot be disabled in staging/production environments"
        )


# ── Token minting ─────────────────────────────────────────────────────


def _platform_role_to_brain_role(
    platform_role: str | None,
    *,
    is_platform_admin: bool = False,
) -> str:
    """Map a platform user role to brain-api's role enum.

    brain-api's ``Role`` literal is ``admin | member | agent | service``.
    The platform has two distinct role domains:

    - tenant roles (``owner``, ``admin``, ``member``, ``viewer``)
    - internal CT platform-staff roles (``CTAdmin``, etc.)

    Only internal platform staff should become brain ``admin`` because
    brain-api admin can query any org via ``require_org_access``. Tenant
    admins stay ``member`` and rely on brain-api's org scoping.

    ``agent`` and ``service`` are reserved for non-human callers and
    intentionally never produced from a UI session.
    """
    if is_platform_admin:
        return "admin"
    return "member"


def _is_platform_admin(user: Mapping[str, Any]) -> bool:
    roles = set(user.get("roles") or [])
    platform_role = user.get("platform_role") or ""
    return bool(roles & _PLATFORM_ADMIN_ROLES or platform_role in _PLATFORM_ADMIN_ROLES)


def _encode_access_context_header(payload: Mapping[str, Any]) -> str:
    """Return Brain's compact base64url access-context header value."""
    raw = json.dumps(dict(payload), separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def access_context_headers(payload: Mapping[str, Any]) -> dict[str, str]:
    """Return the access-context header *and* its HMAC signature header.

    brain-api rejects an unsigned ``X-Brain-Access-Context`` (it is the
    forgery vector for admin / cross-org escalation), so we sign the encoded
    value with the same secret brain-api uses to validate platform-minted user
    JWTs (``BRAIN_API_USER_JWT_SECRET`` → ``BRAIN_JWT_SECRET``). The signature
    header is ``<ts>.<hex_hmac>`` over ``f"{ts}.{header_value}"``; the
    timestamp lets brain-api reject replays outside its skew window.
    """
    header_value = _encode_access_context_header(payload)
    headers = {"X-Brain-Access-Context": header_value}
    secret = get_settings().BRAIN_API_USER_JWT_SECRET
    if secret:
        ts = int(time.time())
        message = f"{ts}.{header_value}".encode("utf-8")
        signature = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
        headers["X-Brain-Access-Context-Sig"] = f"{ts}.{signature}"
    return headers


def build_user_access_context(user: Mapping[str, Any]) -> dict[str, Any]:
    """Build the Platform AccessContext expected by brain-api read routes."""
    org_id = user.get("org_id")
    user_id = user.get("id") or user.get("user_id") or user.get("sub")
    if not org_id or not user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="user has no organization context",
        )

    return {
        "org_id": int(org_id),
        "user_id": user_id,
        "sub": str(user_id),
        "role": _platform_role_to_brain_role(
            user.get("org_role"),
            is_platform_admin=_is_platform_admin(user),
        ),
        "org_role": user.get("org_role"),
        "repo_scopes": [str(repo) for repo in (user.get("repo_scopes") or [])],
        "repo_access_mode": str(user.get("repo_access_mode") or "all"),
        "channel_scopes": [str(channel) for channel in (user.get("channel_scopes") or [])],
        "channel_access_mode": str(user.get("channel_access_mode") or "all"),
        "permissions": dict(user.get("permissions") or {}),
    }


def mint_user_brain_jwt(
    *,
    user: Mapping[str, Any],
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Mint a brain-api JWT for the given authenticated platform user.

    Returns a ``(token, exp_epoch)`` pair. The token is signed with
    ``BRAIN_API_USER_JWT_SECRET`` (which by default falls through to
    ``BRAIN_JWT_SECRET``, shared with brain-api), TTL is short (default
    5 minutes — long enough for retried UI calls, short enough that a
    leaked token is useless), and the ``aud`` / ``iss`` claims match
    what ``brain_api.auth.jwt._decode`` enforces.

    Raises :class:`HTTPException` 500 on missing config so the failure
    surfaces immediately instead of producing 401s the user can't act on.
    """
    settings = settings or get_settings()

    secret = settings.BRAIN_API_USER_JWT_SECRET
    if not secret:
        # Fail closed — never sign with a default/empty secret.
        logger.error(
            "brain_proxy_missing_secret BRAIN_API_USER_JWT_SECRET / BRAIN_JWT_SECRET unset"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="brain proxy not configured",
        )

    org_id = user.get("org_id")
    user_id = user.get("id")
    if not org_id or not user_id:
        # The platform's ``get_current_user`` always attaches an org;
        # if either is missing we have a bug, not a permission issue.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="user has no organization context",
        )

    now = int(time.time())
    exp = now + max(settings.BRAIN_API_USER_JWT_TTL_SECONDS, 60)
    claims = {
        "sub": str(user_id),
        "org_id": int(org_id),
        "role": _platform_role_to_brain_role(
            user.get("org_role"),
            is_platform_admin=_is_platform_admin(user),
        ),
        "iss": settings.BRAIN_API_USER_JWT_ISSUER,
        "aud": settings.BRAIN_API_USER_JWT_AUDIENCE,
        "iat": now,
        "exp": exp,
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(
        claims,
        secret,
        algorithm=settings.BRAIN_API_USER_JWT_ALGORITHM,
    )
    return token, exp


# ── Header sanitisation ───────────────────────────────────────────────


def _build_forward_headers(
    request: Request,
    brain_jwt: str,
    *,
    access_context: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Return the header set we'll send to brain-api.

    Only headers in ``_FORWARDED_REQUEST_HEADERS`` are passed through;
    everything else (including the platform ``Authorization``) is dropped.
    The Brain access context is set explicitly, with the user JWT retained
    for legacy Brain deployments that still accept fallback JWT auth. A
    fresh request id is generated if the caller didn't supply one — useful
    so platform-side and brain-side logs can be joined for any user-facing 5xx.
    """
    headers: dict[str, str] = {}
    for name, value in request.headers.items():
        lower = name.lower()
        if lower in _FORWARDED_REQUEST_HEADERS:
            headers[name] = value
    headers["Authorization"] = f"Bearer {brain_jwt}"
    if access_context:
        headers.update(access_context_headers(access_context))
    headers.setdefault("X-Request-ID", request.headers.get("x-request-id") or uuid.uuid4().hex)
    return headers


def _build_response_headers(brain_response: httpx.Response) -> dict[str, str]:
    """Return brain-api's response headers minus hop-by-hop fields.

    Starlette/FastAPI re-adds ``Content-Length`` based on the response
    body, and gzip/br is renegotiated by the platform's outer middleware,
    so we strip both.
    """
    headers: dict[str, str] = {}
    for name, value in brain_response.headers.items():
        if name.lower() in _STRIPPED_RESPONSE_HEADERS:
            continue
        headers[name] = value
    return headers


# ── Forwarding ────────────────────────────────────────────────────────


def _path_is_safe(path: str) -> bool:
    """Reject any subpath that smuggles ``..`` segments or absolute URLs.

    FastAPI's ``{path:path}`` matches greedily but doesn't normalise. We
    strictly reject anything that could escape the ``/v2/`` prefix or
    that looks like an attempt to reach a different host.
    """
    if not path or path.startswith("/"):
        return False
    if "://" in path or path.startswith("//"):
        return False
    parts = path.split("/")
    return not any(seg in {"", ".", ".."} for seg in parts)


async def proxy_to_brain(
    *,
    request: Request,
    user: Mapping[str, Any],
    target_subpath: str,
    settings: Settings | None = None,
) -> Response:
    """Proxy a platform-authenticated request to brain-api's ``/v2/...``.

    ``target_subpath`` is the portion AFTER ``/v2/``: e.g. for the
    request ``GET /v2/projects/42/readiness`` the subpath is
    ``projects/42/readiness``.

    The handler is fully async (uses ``httpx.AsyncClient``), single-shot
    (no retries — brain-api handles its own backpressure, and a UI user
    will retry themselves for transient errors), and faithful: brain-api's
    status code, body, and most of its headers reach the browser unchanged.
    """
    settings = settings or get_settings()
    try:
        _validate_target_url(settings)
    except RuntimeError as exc:
        # Misconfiguration (e.g. plain-HTTP brain URL in prod) is an operator
        # problem, not a user problem. Surface it as a 503 with a stable code
        # so ops dashboards can alarm on it instead of getting a generic 500.
        logger.error("brain_proxy_misconfigured error=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="brain proxy misconfigured",
        ) from exc

    if not _path_is_safe(target_subpath):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="invalid path",
        )

    token, _exp = mint_user_brain_jwt(user=user, settings=settings)
    access_context = build_user_access_context(user)
    headers = _build_forward_headers(request, token, access_context=access_context)

    target_url = f"{settings.BRAIN_API_URL}/v2/{target_subpath}"
    method = request.method.upper()

    # For GET/DELETE the body is not consumed; for POST/PUT/PATCH we read
    # the raw bytes so we don't depend on the framework's body cache.
    body: bytes | None = None
    if method in {"POST", "PUT", "PATCH"}:
        body = await request.body()

    started = time.monotonic()
    org_id = user.get("org_id")

    try:
        async with httpx.AsyncClient(
            timeout=settings.BRAIN_API_TIMEOUT_SECONDS,
            follow_redirects=False,
            verify=settings.BRAIN_API_VERIFY_TLS,
        ) as client:
            brain_resp = await client.request(
                method=method,
                url=target_url,
                params=request.query_params.multi_items(),
                content=body,
                headers=headers,
            )
    except httpx.TimeoutException as exc:
        logger.warning(
            "brain_proxy_timeout method=%s path=%s org_id=%s error=%s",
            method, target_subpath, org_id, exc,
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="brain api timeout",
        ) from exc
    except httpx.HTTPError as exc:
        logger.warning(
            "brain_proxy_network_error method=%s path=%s org_id=%s error=%s",
            method, target_subpath, org_id, exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="brain api unreachable",
        ) from exc

    duration_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "brain_proxy_call method=%s path=%s org_id=%s status=%s duration_ms=%s",
        method, target_subpath, org_id, brain_resp.status_code, duration_ms,
    )

    return Response(
        content=brain_resp.content,
        status_code=brain_resp.status_code,
        headers=_build_response_headers(brain_resp),
        media_type=brain_resp.headers.get("content-type"),
    )
