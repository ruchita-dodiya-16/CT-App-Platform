from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import jwt
from fastapi import HTTPException, Request, status

from brain_api.config import get_settings

_DEV_HS256_SECRET = "dev_brain_ingest_jwt_secret_change_me"
_PRODUCTION_ENVS = {"production", "prod", "staging", "stage"}
_REQUIRED_CLAIMS = ["iss", "sub", "aud", "iat", "exp", "jti"]


@dataclass(frozen=True)
class VerifiedProducer:
    producer: str
    service_subject: str
    roles: tuple[str, ...]


def _is_production_like_environment() -> bool:
    candidates = (
        os.getenv("ENV", ""),
        os.getenv("ENVIRONMENT", ""),
        os.getenv("APP_ENV", ""),
        os.getenv("SENTRY_ENVIRONMENT", ""),
    )
    return any(candidate.strip().lower() in _PRODUCTION_ENVS for candidate in candidates)


def _bearer_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing service bearer token")
    token = auth_header.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing service bearer token")
    return token


@lru_cache(maxsize=4)
def _load_jwks(path: str, inline_json: str) -> dict[str, Any]:
    if inline_json:
        return json.loads(inline_json)
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {"keys": []}


def _roles_from_claims(claims: dict[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    for key in ("roles", "scopes", "scope"):
        raw = claims.get(key)
        if isinstance(raw, str):
            values.extend(item for item in raw.split() if item)
        elif isinstance(raw, list):
            values.extend(str(item) for item in raw if str(item))
    return tuple(values)


def _jwt_key_candidates(settings: Any, header: dict[str, Any]) -> list[Any]:
    algorithm = str(header.get("alg", "")).upper()
    kid = header.get("kid")
    if algorithm.startswith("HS"):
        if _is_production_like_environment() and (
            not settings.BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD
            or settings.BRAIN_INGEST_JWT_HS256_SECRET_CURRENT == _DEV_HS256_SECRET
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="HS256 service JWTs are dev-only")
        return [
            secret
            for secret in (
                settings.BRAIN_INGEST_JWT_HS256_SECRET_CURRENT,
                settings.BRAIN_INGEST_JWT_HS256_SECRET_NEXT,
            )
            if secret
        ]

    jwks = _load_jwks(settings.BRAIN_INGEST_JWT_JWKS_PATH, settings.BRAIN_INGEST_JWT_JWKS_JSON)
    keys = [key for key in jwks.get("keys", []) if not kid or key.get("kid") == kid]
    if not keys:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unknown service JWT key id")
    return [jwt.PyJWK.from_dict(key).key for key in keys]


def _verify_service_jwt(request: Request) -> tuple[str, tuple[str, ...]]:
    settings = get_settings()
    token = _bearer_token(request)
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid service JWT") from exc

    algorithm = str(header.get("alg", "")).upper()
    if algorithm == "NONE" or algorithm not in settings.jwt_allowed_algorithms:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Service JWT algorithm is not allowed")

    last_error: Exception | None = None
    for key in _jwt_key_candidates(settings, header):
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=[algorithm],
                issuer=settings.BRAIN_INGEST_JWT_ISSUER,
                audience=settings.BRAIN_INGEST_JWT_AUDIENCE,
                leeway=settings.BRAIN_INGEST_JWT_CLOCK_SKEW_SECONDS,
                options={"require": _REQUIRED_CLAIMS},
            )
            iat = int(claims["iat"])
            if iat - int(time.time()) > settings.BRAIN_INGEST_JWT_CLOCK_SKEW_SECONDS:
                raise jwt.InvalidIssuedAtError("iat is in the future")
            roles = _roles_from_claims(claims)
            if settings.BRAIN_INGEST_JWT_REQUIRED_ROLE not in roles:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing required service role")
            return str(claims["sub"]), roles
        except HTTPException:
            raise
        except jwt.InvalidTokenError as exc:
            last_error = exc
            continue
        except (TypeError, ValueError) as exc:
            last_error = exc
            continue

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid service JWT") from last_error


def _build_signature(
    *,
    producer: str,
    content_sha256: str,
    timestamp: int,
    shared_secret: str,
) -> str:
    payload = f"{timestamp}.{producer}.{content_sha256}".encode("utf-8")
    return hmac.new(shared_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_service_request(request: Request, body: bytes) -> VerifiedProducer:
    settings = get_settings()
    service_subject, roles = _verify_service_jwt(request)
    producer = request.headers.get("x-brain-producer", "").strip()
    if not producer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing producer header")
    if producer not in settings.allowed_producers:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Producer not allowed")

    timestamp_raw = request.headers.get("x-brain-timestamp", "").strip()
    content_sha256 = request.headers.get("x-brain-content-sha256", "").strip()
    signature = request.headers.get("x-brain-signature", "").strip()
    if not timestamp_raw or not content_sha256 or not signature:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing service signature headers")

    try:
        timestamp = int(timestamp_raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature timestamp") from exc

    if abs(int(time.time()) - timestamp) > settings.BRAIN_INGEST_MAX_SKEW_SECONDS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Signature timestamp outside allowed skew")

    computed_hash = hashlib.sha256(body).hexdigest()
    if not hmac.compare_digest(computed_hash, content_sha256):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Body hash mismatch")

    candidate_secrets = [
        secret
        for secret in (
            settings.BRAIN_INGEST_SHARED_SECRET_CURRENT,
            settings.BRAIN_INGEST_SHARED_SECRET_NEXT,
        )
        if secret
    ]
    if not candidate_secrets:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Brain ingest auth is not configured")

    for shared_secret in candidate_secrets:
        expected = _build_signature(
            producer=producer,
            content_sha256=content_sha256,
            timestamp=timestamp,
            shared_secret=shared_secret,
        )
        if hmac.compare_digest(expected, signature):
            return VerifiedProducer(producer=producer, service_subject=service_subject, roles=roles)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid service signature")
