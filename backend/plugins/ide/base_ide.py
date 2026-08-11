"""Base class for IDE plugins.

Any new IDE integration (VS Code, Windsurf, Zed, …) only needs to
subclass ``BaseIDEPlugin`` and implement the required methods. The
generic ``/v1/plugins/{plugin_id}/setup``, ``/poll``, ``/token/refresh``,
``/heartbeat``, ``/sessions``, and ``/hooks`` endpoints handle the rest.
"""

from __future__ import annotations

import hashlib
import logging
from abc import abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Dict

from plugins.base import BasePlugin
from plugins.categories import PluginCategory

logger = logging.getLogger(__name__)

SETUP_TOKEN_TTL_SECONDS = 300


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _hash_nonce(nonce: str) -> str:
    return hashlib.sha256(nonce.encode()).hexdigest()


def _attach_repo_scopes_to_token(token_payload: dict, user: dict) -> None:
    """Populate ``repo_scopes`` + ``repo_access_mode`` on an IDE-mint payload.

    Best-effort: when the lookup fails the token gets ``mode="all"`` with
    an empty scope list so IDE sessions never break on a stale or missing
    ACL row (matches the platform-wide backwards-compat default).
    """
    org_id = user.get("org_id")
    user_id = user.get("id")
    if not org_id or not user_id:
        token_payload["repo_scopes"] = []
        token_payload["repo_access_mode"] = "all"
        return
    try:
        from services.organization_service import OrganizationService

        claims = OrganizationService.get_repo_access_claims(int(org_id), int(user_id))
        token_payload["repo_scopes"] = claims.get("repo_scopes") or []
        token_payload["repo_access_mode"] = claims.get("repo_access_mode", "all")
    except Exception:
        logger.debug("IDE repo_scopes lookup failed", exc_info=True)
        token_payload["repo_scopes"] = []
        token_payload["repo_access_mode"] = "all"


class BaseIDEPlugin(BasePlugin):
    """Shared interface for all IDE plugins.

    Subclasses provide:
    * ``get_default_hook_config()``
    * ``get_token_expiry_minutes()``
    * ``connect`` / ``disconnect`` / ``health_check``
    """

    category = PluginCategory.IDE

    @abstractmethod
    def get_default_hook_config(self) -> Dict[str, bool]:
        """Return default hook-event config for this IDE."""
        ...

    @abstractmethod
    def get_token_expiry_minutes(self) -> float:
        """Return the token expiry in minutes."""
        ...

    # ── Generic IDE lifecycle ─────────────────────────

    def complete_setup(self, nonce: str, user: dict) -> dict:
        """Browser-side: generate API key, bind to nonce."""
        from api.v1.routes.auth import create_access_token
        from database.db import get_db_session
        from database.models.ide_models import IdeSetupToken
        from services.api_key_service import (
            generate_api_key,
            store_api_key,
        )

        expiry_min = self.get_token_expiry_minutes()
        ttl_seconds = int(expiry_min * 60)

        token_payload = {
            "sub": str(user["id"]),
            "email": user["email"],
            "user_name": user["user_name"],
            "roles": user.get("roles", []),
            "org_id": user.get("org_id"),
            "org_role": user.get("org_role"),
            "token_type": "ide_session",
            "ide_type": self.plugin_id,
        }
        _attach_repo_scopes_to_token(token_payload, user)
        jwt_token = create_access_token(token_payload, minutes=expiry_min)

        api_key = generate_api_key()
        store_api_key(api_key, jwt_token, ttl_seconds)

        nonce_hash = _hash_nonce(nonce)
        expires = _utcnow_naive() + timedelta(
            seconds=SETUP_TOKEN_TTL_SECONDS,
        )

        with get_db_session() as session:
            existing = session.query(IdeSetupToken).filter(IdeSetupToken.nonce == nonce_hash).first()
            if existing:
                existing.jwt = api_key
                existing.user_id = user["id"]
                existing.expires_at = expires
                existing.consumed = False
            else:
                row = IdeSetupToken(
                    nonce=nonce_hash,
                    jwt=api_key,
                    user_id=user["id"],
                    expires_at=expires,
                )
                session.add(row)

        logger.info(
            "IDE_AUDIT action=setup_complete plugin=%s user_id=%s",
            self.plugin_id,
            user["id"],
        )
        return {"ok": True}

    @staticmethod
    def poll_setup(nonce: str) -> dict:
        """Extension-side: poll for the API key by nonce."""
        from database.db import get_db_session
        from database.models.ide_models import IdeSetupToken

        nonce_hash = _hash_nonce(nonce)

        with get_db_session() as session:
            row = session.query(IdeSetupToken).filter(IdeSetupToken.nonce == nonce_hash).first()
            if not row:
                return {"status": "pending"}
            if row.consumed:
                return {
                    "status": "consumed",
                    "error": "Token already consumed",
                }
            if row.expires_at < _utcnow_naive():
                return {
                    "status": "expired",
                    "error": "Token expired",
                }
            if not row.jwt:
                return {"status": "pending"}

            row.consumed = True
            token_value = row.jwt
            row.jwt = None
            logger.info(
                "IDE_AUDIT action=poll_delivered user_id=%s",
                row.user_id,
            )
            return {"status": "ready", "token": token_value}

    def refresh_token(self, user: dict, old_bearer: str) -> dict:
        """Rotate the API key, revoke the old one."""
        from api.v1.routes.auth import create_access_token
        from database.db import get_db_session
        from database.models.ide_models import IdeSession
        from services.api_key_service import (
            generate_api_key,
            is_api_key,
            revoke_api_key,
            store_api_key,
        )

        expiry_min = self.get_token_expiry_minutes()
        ttl_seconds = int(expiry_min * 60)

        token_payload = {
            "sub": str(user["id"]),
            "email": user["email"],
            "user_name": user["user_name"],
            "roles": user.get("roles", []),
            "org_id": user.get("org_id"),
            "org_role": user.get("org_role"),
            "token_type": "ide_session",
            "ide_type": self.plugin_id,
        }
        _attach_repo_scopes_to_token(token_payload, user)
        new_jwt = create_access_token(token_payload, minutes=expiry_min)

        new_api_key = generate_api_key()
        store_api_key(new_api_key, new_jwt, ttl_seconds)

        raw_old = old_bearer.replace("Bearer ", "").strip()
        if is_api_key(raw_old):
            revoke_api_key(raw_old)

        now = _utcnow_naive()
        with get_db_session() as session:
            existing = (
                session.query(IdeSession)
                .filter(
                    IdeSession.user_id == user["id"],
                    IdeSession.ide_type == self.plugin_id,
                )
                .first()
            )
            if existing:
                existing.last_heartbeat = now
                existing.last_active_at = now
                existing.status = "active"
                existing.disconnected_at = None
            else:
                session.add(
                    IdeSession(
                        user_id=user["id"],
                        org_id=user.get("org_id"),
                        ide_type=self.plugin_id,
                        extension_version="1.0.0",
                        status="active",
                        last_heartbeat=now,
                        last_active_at=now,
                    )
                )

        logger.info(
            "IDE_AUDIT action=token_refreshed plugin=%s user_id=%s",
            self.plugin_id,
            user["id"],
        )
        return {"token": new_api_key}

    def end_session(self, user: dict) -> dict:
        """Mark the IDE session as disconnected.

        Also emits a terminal ``raw.ide`` envelope to Brain when enabled, so
        the per-session timeline closes cleanly. The emit is best-effort;
        failures never block the disconnect path.
        """
        from database.db import get_db_session
        from database.models.ide_models import IdeSession

        now = _utcnow_naive()
        session_duration_ms: int | None = None
        connected_at = None
        with get_db_session() as session:
            existing = (
                session.query(IdeSession)
                .filter(
                    IdeSession.user_id == user["id"],
                    IdeSession.ide_type == self.plugin_id,
                )
                .first()
            )
            if existing:
                connected_at = existing.connected_at or existing.last_active_at
                existing.status = "disconnected"
                existing.last_active_at = now
                existing.disconnected_at = now

        if connected_at:
            try:
                session_duration_ms = int(
                    (now - connected_at).total_seconds() * 1000
                )
            except Exception:
                session_duration_ms = None

        try:
            from services.brain_bridge import fork_emit_raw_ide as _emit

            _emit(
                {
                    "kind": "session_end",
                    "event_type": "sessionEnd",
                    "hook_event": "sessionEnd",
                    "org_id": user.get("org_id"),
                    "actor": user.get("email") or user.get("id"),
                    "ide_source": self.plugin_id,
                    "agent": {"kind": self.plugin_id},
                    "session_duration_ms": session_duration_ms,
                    "verdict": "allow",
                }
            )
        except Exception:
            logger.debug("brain raw.ide session_end emit failed", exc_info=True)

        logger.info(
            "IDE_AUDIT action=session_ended plugin=%s user_id=%s",
            self.plugin_id,
            user["id"],
        )
        return {"ok": True, "status": "disconnected"}

    def record_heartbeat(
        self,
        user: dict,
        extension_version: str = "1.0.0",
    ) -> dict:
        """Record a heartbeat from the extension."""
        from database.db import get_db_session
        from database.models.ide_models import IdeSession

        now = _utcnow_naive()
        with get_db_session() as session:
            existing = (
                session.query(IdeSession)
                .filter(
                    IdeSession.user_id == user["id"],
                    IdeSession.ide_type == self.plugin_id,
                )
                .first()
            )
            if existing:
                existing.last_heartbeat = now
                existing.last_active_at = now
                existing.status = "active"
                existing.extension_version = extension_version
                existing.disconnected_at = None
            else:
                session.add(
                    IdeSession(
                        user_id=user["id"],
                        org_id=user.get("org_id"),
                        ide_type=self.plugin_id,
                        extension_version=extension_version,
                        status="active",
                        last_heartbeat=now,
                        last_active_at=now,
                    )
                )
        return {"ok": True}

    @staticmethod
    def list_sessions(org_id: int, ide_type: str | None = None) -> dict:
        """List IDE sessions for an org (active and recently inactive)."""
        from database.db import get_db_session
        from database.models.ide_models import IdeSession
        from database.models.user_models import User

        with get_db_session() as session:
            q = (
                session.query(IdeSession, User)
                .outerjoin(User, User.id == IdeSession.user_id)
                .filter(IdeSession.org_id == org_id)
            )
            if ide_type:
                q = q.filter(IdeSession.ide_type == ide_type)
            rows = q.order_by(IdeSession.last_active_at.desc().nullslast()).all()

            now = _utcnow_naive()
            sessions = []
            for s, u in rows:
                active_ts = s.last_active_at or s.last_heartbeat
                is_active = s.status == "active" and active_ts is not None and (now - active_ts).total_seconds() < 600
                sessions.append(
                    {
                        "id": s.id,
                        "user_id": s.user_id,
                        "user_name": u.user_name if u else None,
                        "user_email": u.email if u else None,
                        "ide_type": s.ide_type,
                        "extension_version": s.extension_version,
                        "last_active_at": (
                            (s.last_active_at or s.last_heartbeat).isoformat()
                            if (s.last_active_at or s.last_heartbeat)
                            else None
                        ),
                        "disconnected_at": (s.disconnected_at.isoformat() if s.disconnected_at else None),
                        "status": s.status,
                        "is_active": is_active,
                    }
                )

            return {"sessions": sessions}
