"""HTTP clients to brain-api / brain-assembler + Redpanda producer.

Each helper guards against Brain being down; on failure they log + return None.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from core.config import get_settings
from services.brain_bridge.security import build_signed_headers
from services.brain_bridge.tokens import get_service_jwt

log = logging.getLogger(__name__)

_BRAIN_API_URL = os.getenv("BRAIN_API_URL", "http://brain-api:8080")
_BRAIN_ASSEMBLER_URL = os.getenv("BRAIN_ASSEMBLER_URL", "http://brain-assembler:8081")
_BRAIN_REDPANDA = os.getenv("BRAIN_REDPANDA_BOOTSTRAP", "redpanda:9092")
_BRAIN_TIMEOUT_S = float(os.getenv("BRAIN_TIMEOUT_S", "0.5"))
_BRAIN_TIMEOUT_VERIFY_S = float(os.getenv("BRAIN_VERIFY_TIMEOUT_S", "1.5"))


@dataclass(frozen=True)
class BrainAccessContext:
    org_id: int
    user_id: int | str | None = None
    role: str = "member"
    org_role: str | None = None
    repo_scopes: list[str] = field(default_factory=list)
    repo_access_mode: str = "all"
    channel_scopes: list[str] = field(default_factory=list)
    channel_access_mode: str = "all"
    permissions: dict[str, list[str]] = field(default_factory=dict)

    @classmethod
    def for_user(cls, user: Mapping[str, Any]) -> "BrainAccessContext":
        org_id = int(user.get("org_id") or 0)
        user_id = user.get("id") or user.get("user_id") or user.get("sub")
        if org_id <= 0 or user_id is None:
            raise ValueError("Brain access context requires org_id and user id")
        role = str(user.get("org_role") or user.get("role") or "member")
        repo_claims = {
            "repo_scopes": list(user.get("repo_scopes") or []),
            "repo_access_mode": user.get("repo_access_mode") or "all",
        }
        permissions = user.get("permissions")
        channel_claims: dict[str, Any] = {
            "channel_scopes": list(user.get("channel_scopes") or []),
            "channel_access_mode": user.get("channel_access_mode") or "all",
        }
        try:
            from services.organization_service import OrganizationService

            repo_claims = OrganizationService.get_repo_access_claims(org_id, int(user_id))
            permissions = OrganizationService.get_member_permissions(org_id, int(user_id))
        except Exception:
            log.debug("brain_access_context.org_claims_failed", exc_info=True)
        try:
            from services.org_slack_channels_service import OrgSlackChannelService

            channel_claims = OrgSlackChannelService.get_channel_access_claims(
                org_id=org_id,
                user_id=int(user_id),
                org_role=role,
            )
        except Exception:
            log.debug("brain_access_context.channel_claims_failed", exc_info=True)
        return cls(
            org_id=org_id,
            user_id=user_id,
            role=role,
            org_role=role,
            repo_scopes=[str(r) for r in repo_claims.get("repo_scopes") or []],
            repo_access_mode=str(repo_claims.get("repo_access_mode") or "all"),
            channel_scopes=[str(c) for c in channel_claims.get("channel_scopes") or []],
            channel_access_mode=str(channel_claims.get("channel_access_mode") or "all"),
            permissions={
                str(resource): [str(action) for action in actions] for resource, actions in (permissions or {}).items()
            },
        )

    @classmethod
    def system(cls, org_id: int) -> "BrainAccessContext":
        return cls(
            org_id=int(org_id),
            user_id="system",
            role="system",
            org_role="system",
            repo_access_mode="all",
            channel_access_mode="all",
            permissions={"*": ["*"]},
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "org_id": int(self.org_id),
            "user_id": self.user_id,
            "sub": str(self.user_id) if self.user_id is not None else None,
            "role": self.role,
            "org_role": self.org_role,
            "repo_scopes": list(self.repo_scopes),
            "repo_access_mode": self.repo_access_mode,
            "channel_scopes": list(self.channel_scopes),
            "channel_access_mode": self.channel_access_mode,
            "permissions": dict(self.permissions),
        }


def _encode_access_context_header(context: BrainAccessContext | Mapping[str, Any] | None) -> str:
    if context is None:
        return ""
    payload = context.to_payload() if isinstance(context, BrainAccessContext) else dict(context)
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _signed_json_headers(
    *,
    body: bytes,
    access_context: BrainAccessContext | Mapping[str, Any] | None,
) -> dict[str, str]:
    settings = get_settings()
    if not settings.BRAIN_INGEST_SHARED_SECRET_CURRENT:
        return {"Content-Type": "application/json"}
    context_header = _encode_access_context_header(access_context)
    headers = build_signed_headers(
        producer=settings.BRAIN_INGEST_PRODUCER_ID,
        body=body,
        shared_secret=settings.BRAIN_INGEST_SHARED_SECRET_CURRENT,
        access_context=context_header,
    )
    headers["Authorization"] = f"Bearer {get_service_jwt(settings)}"
    return headers


class BrainBridgeClient:
    def __init__(
        self,
        *,
        base_url: str,
        timeout_s: float = _BRAIN_TIMEOUT_S,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout_s, http2=False)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def post(
        self,
        path: str,
        body: Mapping[str, Any],
        *,
        jwt: str | None = None,
        access_context: BrainAccessContext | Mapping[str, Any] | None = None,
        timeout_s: float | None = None,
    ) -> Any | None:
        payload = dict(body)
        if access_context is not None:
            ctx_payload = (
                access_context.to_payload() if isinstance(access_context, BrainAccessContext) else dict(access_context)
            )
            payload["_access_context"] = ctx_payload
        body_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8")
        headers = _signed_json_headers(body=body_bytes, access_context=None)
        if jwt and access_context is None:
            log.debug("brain_bridge.legacy_jwt_ignored", extra={"path": path})
        url = f"{self._base_url}{path}"
        try:
            resp = await self._client.post(
                url, content=body_bytes, headers=headers, timeout=timeout_s or _BRAIN_TIMEOUT_S
            )
            if resp.status_code >= 400:
                log.warning(
                    "brain_bridge.http_error",
                    extra={
                        "path": path,
                        "status": resp.status_code,
                        "body": resp.text[:500],
                    },
                )
                return None
            return resp.json()
        except Exception as exc:
            log.warning(
                "brain_bridge.http_failed",
                extra={"path": path, "err": type(exc).__name__},
            )
            return None

    async def get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        *,
        jwt: str | None = None,
        access_context: BrainAccessContext | Mapping[str, Any] | None = None,
        return_error: bool = False,
    ) -> Any | None:
        """GET against Brain.

        Default behaviour (back-compat): returns the decoded JSON on 2xx and
        ``None`` on every other outcome (network failure, 4xx, 5xx).

        When ``return_error=True`` callers can disambiguate Brain's HTTP-level
        rejection (e.g. 422 from a contract mismatch) from "Brain is offline"
        by inspecting the returned envelope::

            { "_status": <int>, "_brain_error": True, "_body": <decoded-json|None> }

        Transport-level failures still return ``None`` in this mode.
        """
        headers = _signed_json_headers(body=b"", access_context=access_context)
        if jwt and access_context is None:
            log.debug("brain_bridge.legacy_jwt_ignored", extra={"path": path})
        url = f"{self._base_url}{path}"
        try:
            resp = await self._client.get(url, params=dict(params or {}), headers=headers)
            if resp.status_code >= 400:
                if return_error:
                    body: Any = None
                    try:
                        body = resp.json()
                    except Exception:
                        body = None
                    return {
                        "_status": resp.status_code,
                        "_brain_error": True,
                        "_body": body,
                    }
                log.warning(
                    "brain_bridge.http_error",
                    extra={
                        "path": path,
                        "status": resp.status_code,
                        "body": resp.text[:500],
                    },
                )
                return None
            return resp.json()
        except Exception as exc:
            log.warning(
                "brain_bridge.http_failed",
                extra={"path": path, "err": type(exc).__name__},
            )
            return None


_API_CLIENT: BrainBridgeClient | None = None
_ASM_CLIENT: BrainBridgeClient | None = None


def bridge_brain_api() -> BrainBridgeClient:
    global _API_CLIENT
    if _API_CLIENT is None:
        _API_CLIENT = BrainBridgeClient(base_url=_BRAIN_API_URL)
    return _API_CLIENT


def bridge_assembler() -> BrainBridgeClient:
    global _ASM_CLIENT
    if _ASM_CLIENT is None:
        _ASM_CLIENT = BrainBridgeClient(base_url=_BRAIN_ASSEMBLER_URL, timeout_s=1.0)
    return _ASM_CLIENT


# ---- Lazy aiokafka producer ------------------------------------------------
#
# aiokafka producers are bound to the asyncio loop where they are started.
# The platform can invoke Brain bridge hooks from different loops, so a single
# process-wide producer can fail with "Future attached to a different loop".
_PRODUCERS_BY_LOOP: dict[int, Any] = {}
_PRODUCER_LOCKS_BY_LOOP: dict[int, asyncio.Lock] = {}


async def bridge_producer() -> Any | None:
    """Returns a started AIOKafkaProducer or None if Redpanda is unreachable."""
    loop = asyncio.get_running_loop()
    loop_id = id(loop)
    lock = _PRODUCER_LOCKS_BY_LOOP.get(loop_id)
    if lock is None:
        lock = asyncio.Lock()
        _PRODUCER_LOCKS_BY_LOOP[loop_id] = lock

    async with lock:
        producer = _PRODUCERS_BY_LOOP.get(loop_id)
        if producer is not None:
            return producer
        try:
            from aiokafka import AIOKafkaProducer  # type: ignore[import-untyped]

            producer = AIOKafkaProducer(
                bootstrap_servers=_BRAIN_REDPANDA,
                client_id="brain-bridge",
                acks="all",
                enable_idempotence=True,
                compression_type="gzip",
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
                linger_ms=10,
            )
            await producer.start()
            _PRODUCERS_BY_LOOP[loop_id] = producer
            return producer
        except Exception as exc:
            log.warning("brain_bridge.producer_unavailable", extra={"err": type(exc).__name__})
            _PRODUCERS_BY_LOOP.pop(loop_id, None)
            return None


__all__ = [
    "BrainAccessContext",
    "BrainBridgeClient",
    "bridge_brain_api",
    "bridge_assembler",
    "bridge_producer",
]
