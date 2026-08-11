from __future__ import annotations

import os
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

import jwt

_DEV_HS256_SECRET = "dev_brain_ingest_jwt_secret_change_me"
_PRODUCTION_ENVS = {"production", "prod", "staging", "stage"}
_TOKEN_REFRESH_SKEW_SECONDS = 60
_cached_token: tuple[str, int] | None = None


def _is_production_like_environment() -> bool:
    candidates = (
        os.getenv("ENV", ""),
        os.getenv("ENVIRONMENT", ""),
        os.getenv("APP_ENV", ""),
        os.getenv("SENTRY_ENVIRONMENT", ""),
    )
    return any(candidate.strip().lower() in _PRODUCTION_ENVS for candidate in candidates)


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache(maxsize=4)
def _read_private_key(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _signing_key(settings: Any) -> str:
    algorithm = settings.BRAIN_INGEST_JWT_ALGORITHM.upper()
    if algorithm.startswith("HS"):
        secret = settings.BRAIN_INGEST_JWT_HS256_SECRET
        if _is_production_like_environment() and (
            not settings.BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD or secret == _DEV_HS256_SECRET
        ):
            raise RuntimeError(
                "BRAIN_INGEST_JWT_HS256_SECRET is dev-only; configure asymmetric JWT signing in production"
            )
        if not secret:
            raise RuntimeError("BRAIN_INGEST_JWT_HS256_SECRET is not configured")
        return secret

    if settings.BRAIN_INGEST_JWT_PRIVATE_KEY:
        return settings.BRAIN_INGEST_JWT_PRIVATE_KEY
    if settings.BRAIN_INGEST_JWT_PRIVATE_KEY_PATH:
        return _read_private_key(settings.BRAIN_INGEST_JWT_PRIVATE_KEY_PATH)
    raise RuntimeError("BRAIN_INGEST_JWT_PRIVATE_KEY or BRAIN_INGEST_JWT_PRIVATE_KEY_PATH is required")


def issue_service_jwt(settings: Any) -> tuple[str, int]:
    now = int(time.time())
    ttl_seconds = max(int(settings.BRAIN_INGEST_JWT_TTL_SECONDS), 60)
    exp = now + ttl_seconds
    claims: dict[str, Any] = {
        "iss": settings.BRAIN_INGEST_JWT_ISSUER,
        "sub": settings.BRAIN_INGEST_JWT_SUBJECT,
        "aud": settings.BRAIN_INGEST_JWT_AUDIENCE,
        "iat": now,
        "exp": exp,
        "jti": uuid.uuid4().hex,
        "roles": _split_csv(settings.BRAIN_INGEST_JWT_ROLES),
        "service_name": settings.BRAIN_INGEST_PRODUCER_ID,
    }
    headers = {"kid": settings.BRAIN_INGEST_JWT_KEY_ID} if settings.BRAIN_INGEST_JWT_KEY_ID else None
    token = jwt.encode(
        claims,
        _signing_key(settings),
        algorithm=settings.BRAIN_INGEST_JWT_ALGORITHM,
        headers=headers,
    )
    return token, exp


def get_service_jwt(settings: Any) -> str:
    global _cached_token
    now = int(time.time())
    if _cached_token and _cached_token[1] - _TOKEN_REFRESH_SKEW_SECONDS > now:
        return _cached_token[0]
    _cached_token = issue_service_jwt(settings)
    return _cached_token[0]
