"""
Rate Limiting Middleware — centralized for all v1 endpoints.

Enforcement is **per-identity** so requests from different users or different
networks never interfere with each other:

- Authenticated requests  → limited per ``user_id``
- Unauthenticated requests → limited per ``client_ip``

A high-threshold DDoS circuit-breaker shared across all identities is also
maintained, but its limit is set to 50× the per-identity limit so a single
attacker can fill at most 2% of it.

Uses Redis-backed counters via ``RateLimitService``.
Reads JWT settings from ``core.config`` (no ad-hoc env reads).
"""

from __future__ import annotations

from typing import Callable, Optional

import jwt
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from core.config import get_settings
from services.rate_limit_service import RateLimitService

SKIP_PATHS = {
    "/health",
    "/",
    "/docs",
    "/redoc",
    "/openapi.json",
}

SKIP_PREFIXES = [
    "/ws",
]


def _extract_user_id(request: Request) -> Optional[int]:
    """Extract user ID from a Bearer JWT without raising."""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    settings = get_settings()
    try:
        payload = jwt.decode(
            auth[7:],
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        uid = payload.get("sub")
        return int(uid) if uid else None
    except (jwt.InvalidTokenError, ValueError, KeyError):
        return None


def _client_ip(request: Request) -> str:
    """
    Resolve the real client IP.

    Reads ``X-Forwarded-For`` (first entry, set by the nginx reverse proxy)
    then ``X-Real-IP``, then falls back to the direct connection address.
    The nginx proxy is the only entity that sets these headers on the internal
    network, so spoofing via request headers is not possible.
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip
    if request.client:
        return request.client.host
    return "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Per-identity rate limiting with standard ``X-RateLimit-*`` headers.

    Degrades gracefully (fail-open) when Redis is unavailable so a Redis
    outage never takes down the API.
    """

    def __init__(
        self,
        app: ASGIApp,
        enabled: bool = True,
        skip_paths: Optional[set] = None,
        skip_prefixes: Optional[list] = None,
    ):
        super().__init__(app)
        self.enabled = enabled
        self.skip_paths = skip_paths or SKIP_PATHS
        self.skip_prefixes = skip_prefixes or SKIP_PREFIXES

    def _should_skip(self, path: str) -> bool:
        if path in self.skip_paths:
            return True
        return any(path.startswith(p) for p in self.skip_prefixes)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not self.enabled:
            return await call_next(request)

        path = request.url.path
        if self._should_skip(path):
            return await call_next(request)

        user_id = _extract_user_id(request)
        ip = _client_ip(request)

        allowed, info = await run_in_threadpool(
            RateLimitService.check_rate_limit,
            path=path,
            user_id=user_id,
            client_ip=ip,
            increment=True,
        )

        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please slow down.",
                    "limit": info["limit"],
                    "retry_after": info["retry_after"],
                    "limit_type": info["limit_type"],
                },
                headers={
                    "X-RateLimit-Limit": str(info["limit"]),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(info["reset_at"]),
                    "Retry-After": str(info["retry_after"]),
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(info["limit"])
        response.headers["X-RateLimit-Remaining"] = str(info["remaining"])
        response.headers["X-RateLimit-Reset"] = str(info["reset_at"])
        return response
