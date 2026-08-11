"""
V1 Authentication routes — the ONLY auth surface.

Consolidates password auth, OAuth (GitHub/Google/Azure DevOps),
SSO, profile, org switching, and provider management.

# Unified OAuth Callback Design

Each provider uses ONE registered callback URL:

    {API_BASE}/v1/auth/oauth/{provider}/callback

Both the user-login flow AND the plugin-integration flow arrive at this
same endpoint.  The ``state`` query parameter is a signed JWT that encodes
which flow to execute and all context needed to complete it.

Flow differentiation:
  state.flow == "auth"        → login / account-linking  (handled here)
  state.flow == "integration" → plugin connection        (delegated to
                                  plugins.py:_complete_plugin_oauth)

See ``core/oauth_state.py`` for the state encoder/decoder and
``docs/For-Developers/OAUTH_UNIFIED_CALLBACK.md`` for the full design.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from api.v1.schemas.auth import LoginRequest, SignupRequest, SwitchOrgRequest
from core.config import get_settings
from core.oauth_state import decode_oauth_state, encode_oauth_state
from services.auth_service import AuthService
from services.oauth_providers import OAuthCapability, OAuthProviderRegistry
from services.organization_service import OrganizationService
from services.rbac import get_current_user
from services.sso_service import SAMLService, SSOService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/auth", tags=["Auth"])


FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8080").rstrip("/")


def create_access_token(payload: dict, minutes: float | None = None) -> str:
    settings = get_settings()
    if minutes is None:
        minutes = settings.JWT_EXPIRY_HOURS * 60
    to_encode = payload.copy()
    now = datetime.now(timezone.utc)
    to_encode.update(
        {
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=minutes)).timestamp()),
        }
    )
    return jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


# ────────────── Password Auth ──────────────


@router.post("/signup")
async def signup(req: SignupRequest):
    try:
        user = AuthService.create_user(
            email=req.email,
            user_name=req.user_name,
            password=req.password,
            auth_provider="password",
            default_role="Default Role",
        )
        # Business event — user signed up
        try:
            from observability.context import set_context
            from observability.posthog import track_event

            set_context(user_id=str(user["id"]), user_email=user["email"])
            track_event(
                "user.signup",
                {
                    "auth_provider": "password",
                    "user_email": user["email"],
                },
                distinct_id=str(user["id"]),
            )
        except Exception:
            pass
        return {
            "message": "User created successfully",
            "user": {
                "id": user["id"],
                "email": user["email"],
                "user_name": user["user_name"],
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=500, detail="Registration failed. Please try again.")


@router.post("/login")
async def login(req: LoginRequest):
    user = AuthService.authenticate_password(req.email, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    permissions: dict = {}
    token_payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "user_name": user["user_name"],
        "roles": user["roles"],
    }
    response_data = {
        "id": user["id"],
        "email": user["email"],
        "user_name": user["user_name"],
        "roles": user["roles"],
        "permissions": permissions,
        "must_change_password": user.get("must_change_password", False),
    }

    if req.org_slug:
        org = OrganizationService.get_organization_by_slug(req.org_slug)
        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")
        member = OrganizationService.get_member(org.id, user["id"])
        if not member or not member.is_active:
            raise HTTPException(status_code=403, detail="You are not a member of this organization")
        token_payload["org_id"] = org.id
        token_payload["org_role"] = member.role
        _attach_repo_scopes(token_payload, response_data, org.id, user["id"])
        response_data["org_id"] = org.id
        response_data["org_role"] = member.role
        response_data["org_name"] = org.display_name or org.name
        org_role_perms = OrganizationService.get_role_permissions(org.id, member.role)
        if org_role_perms:
            response_data["org_permissions"] = org_role_perms

    all_memberships = OrganizationService.get_user_memberships(user["id"])
    active_orgs = []
    for m in all_memberships:
        if not m.is_active:
            continue
        org_check = OrganizationService.get_organization(m.organization_id)
        if org_check and org_check.status == "active":
            active_orgs.append(
                {
                    "id": m.organization_id,
                    "name": org_check.name,
                    "display_name": org_check.display_name,
                    "slug": org_check.slug,
                    "role": m.role,
                    "is_active": m.is_active,
                    "logo_url": org_check.logo_url,
                }
            )
    if active_orgs:
        response_data["organizations"] = active_orgs

    token = create_access_token(token_payload)
    return {"message": "Login successful", "user": response_data, "token": token}


def _attach_repo_scopes(
    token_payload: dict,
    response_data: dict | None,
    org_id: int,
    user_id: int,
) -> None:
    """Populate ``repo_scopes`` + ``repo_access_mode`` on the JWT mint payload.

    Phase H Repo RBAC. Best-effort: any failure logs and degrades to
    ``mode="all"`` with an empty scope list so existing logins never
    break.
    """
    try:
        claims = OrganizationService.get_repo_access_claims(org_id, user_id)
    except Exception:
        logger.debug("repo_scopes claim lookup failed", exc_info=True)
        claims = {"repo_scopes": [], "repo_access_mode": "all"}
    token_payload["repo_scopes"] = claims.get("repo_scopes") or []
    token_payload["repo_access_mode"] = claims.get("repo_access_mode") or "all"
    if response_data is not None:
        response_data["repo_scopes"] = token_payload["repo_scopes"]
        response_data["repo_access_mode"] = token_payload["repo_access_mode"]


# ────────────── Password Reset ──────────────


@router.post("/forgot-password")
async def forgot_password(request: Request):
    """
    Request a password reset email.

    Generates a 60-minute, one-time-use token stored in the user's
    ``profile_data`` JSON column and sends an email with a reset link.

    **Reset URL construction:** ``FRONTEND_URL`` may be a path-only value
    (e.g. ``/app``) in Docker / local-dev environments.  When that is the
    case the full URL is reconstructed from the ``X-Forwarded-Proto`` and
    ``X-Forwarded-Host`` proxy headers so the link is always absolute.

    The response is intentionally vague to prevent user enumeration:
    the same 200 message is returned whether or not the email exists.

    **Constraints:**
    - Only password-auth users (``auth_provider`` in ``{'password', None}``) are eligible.
    - OAuth users (GitHub, Google, …) receive no email and no error.
    """
    import secrets as _secrets

    from database.db import get_db_session
    from database.models.user_models import User
    from shared.email import send_email

    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="email is required")

    RESET_EXPIRES_MINUTES = 60

    with get_db_session() as db:
        user = db.query(User).filter(User.email == email, User.is_active == True).first()  # noqa: E712
        if user and user.auth_provider in ("password", None):
            token = _secrets.token_urlsafe(32)
            expires = datetime.now(timezone.utc) + timedelta(minutes=RESET_EXPIRES_MINUTES)
            profile = dict(user.profile_data or {})
            profile["password_reset_token"] = token
            profile["password_reset_expires"] = expires.isoformat()
            user.profile_data = profile
            db.commit()

            # FRONTEND_URL may be a path-only value (e.g. "/app") in local/Docker
            # environments. When that's the case, reconstruct the full origin from
            # the incoming request so the link in the email is always absolute.
            if FRONTEND_URL.startswith("http"):
                _base = FRONTEND_URL
            else:
                _scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
                _host = request.headers.get("x-forwarded-host") or request.url.netloc
                _base = f"{_scheme}://{_host}{FRONTEND_URL}"
            reset_url = f"{_base}/reset-password?token={token}"
            send_email(
                subject="Reset your CognitivTrust password",
                recipients=[email],
                html=f"""
                <p>Hi {user.user_name},</p>
                <p>We received a request to reset your CognitivTrust password.
                   Click the link below within {RESET_EXPIRES_MINUTES} minutes:</p>
                <p><a href="{reset_url}" style="color:#6366f1">Reset Password</a></p>
                <p>If you did not request this, please ignore this email.</p>
                <p style="color:#888;font-size:12px">Link: {reset_url}</p>
                """,
                text=f"Reset your password: {reset_url}\n\nThis link expires in {RESET_EXPIRES_MINUTES} minutes.",
            )

    return {"message": "If that email is registered, a reset link has been sent."}


@router.post("/reset-password")
async def reset_password(request: Request):
    """
    Consume a one-time password-reset token and set a new password.

    **Token lifecycle:**
    - Token is looked up across all active users' ``profile_data``.
    - Expiry is validated (UTC-aware); a 400 is returned if expired.
    - On success the token **and** the expiry key are removed from
      ``profile_data`` so the link cannot be reused.
    - ``must_change_password`` is also cleared and ``auth_provider`` is
      set to ``"password"`` so SSO users who reset via email become
      password-auth users.

    **Errors (400):** missing fields, short password (<8 chars),
    invalid/missing token, missing expiry, malformed expiry, expired token.
    """
    from database.db import get_db_session
    from database.models.user_models import User
    from utils.security import hash_password

    body = await request.json()
    token = (body.get("token") or "").strip()
    new_password = (body.get("password") or "").strip()

    if not token or not new_password:
        raise HTTPException(status_code=400, detail="token and password are required")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    with get_db_session() as db:
        users = db.query(User).filter(User.is_active == True).all()  # noqa: E712
        target = None
        for u in users:
            p = u.profile_data or {}
            if p.get("password_reset_token") == token:
                target = u
                break

        if not target:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        profile = target.profile_data or {}
        expires_str = profile.get("password_reset_expires")
        if not expires_str:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        try:
            expires = datetime.fromisoformat(expires_str)
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        if datetime.now(timezone.utc) > expires:
            raise HTTPException(status_code=400, detail="Reset token has expired. Please request a new one.")

        target.password_hash = hash_password(new_password)
        target.must_change_password = False
        target.auth_provider = "password"
        # Create a NEW dict object to force SQLAlchemy to detect the mutation on
        # the JSON column and persist the token removal on commit.
        clean_profile = {
            k: v for k, v in profile.items() if k not in ("password_reset_token", "password_reset_expires")
        }
        target.profile_data = clean_profile
        db.commit()

    return {"message": "Password updated successfully. You can now log in."}


@router.post("/change-password")
async def change_password(request: Request, user: dict = Depends(get_current_user)):
    """
    Change the password for the currently authenticated user.

    **Two modes:**

    - **Voluntary** (``must_change_password = false``): ``current_password``
      is required and validated before the change is applied.
    - **Forced** (``must_change_password = true``): ``current_password`` is
      optional/ignored — the admin set the password so the user cannot know
      it.  Any value (including empty string) is accepted to skip verification.

    On success ``must_change_password`` is cleared and ``auth_provider`` is
    set to ``"password"``.

    **Authentication:** Bearer token required (``Authorization: Bearer <token>``).

    **Errors (400):** missing ``new_password``, password shorter than 8 chars,
    missing ``current_password`` in voluntary mode, incorrect current password.
    **Errors (404):** user not found or inactive.
    """
    from database.db import get_db_session
    from database.models.user_models import User
    from utils.security import hash_password, verify_password

    body = await request.json()
    current_password = (body.get("current_password") or "").strip()
    new_password = (body.get("new_password") or "").strip()

    if not new_password:
        raise HTTPException(status_code=400, detail="new_password is required")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    with get_db_session() as db:
        db_user = db.query(User).filter(User.id == user["id"], User.is_active == True).first()  # noqa: E712
        if not db_user:
            raise HTTPException(status_code=404, detail="User not found")

        # If must_change_password is set, allow skipping old-password verification
        if not db_user.must_change_password:
            if not current_password:
                raise HTTPException(status_code=400, detail="current_password is required")
            if not db_user.password_hash or not verify_password(current_password, db_user.password_hash):
                raise HTTPException(status_code=400, detail="Current password is incorrect")

        db_user.password_hash = hash_password(new_password)
        db_user.must_change_password = False
        db_user.auth_provider = "password"
        db.commit()

        # Invalidate the user cache so the next /me call immediately reflects
        # must_change_password=False instead of serving a stale cached value.
        from core.cache import user_cache

        user_cache.delete(f"user:{db_user.id}")

    return {"message": "Password changed successfully"}


# ────────────── OAuth ──────────────


@router.post("/oauth/{provider}/prepare-link")
async def prepare_link(
    provider: str,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Prepare session for OAuth account-linking mode.

    Stores the authenticated user's ID in the session so the subsequent
    oauth_login call (with mode=link) can embed it in the signed state JWT.
    """
    request.session["link_user_id"] = user["id"]
    request.session["link_provider"] = provider
    return {"ok": True}


@router.get("/oauth/{provider}/login")
async def oauth_login(
    provider: str,
    request: Request,
    redirect_uri: Optional[str] = Query(None),
    mode: str = Query("login"),
):
    """Start an OAuth flow — redirects to the IdP.

    All context (flow type, mode, redirect target, link user) is encoded
    into a signed ``state`` JWT so the unified callback can reconstruct it
    without relying on server-side session state.
    """
    prov = OAuthProviderRegistry.get(provider)

    if not prov:
        raise HTTPException(status_code=400, detail=f"Unknown OAuth provider: {provider}")

    if not prov.supports(OAuthCapability.LOGIN_MODE) and mode == "login":
        raise HTTPException(status_code=400, detail=f"Provider {provider} doesn't support login")

    api_base = (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
    callback_url = f"{api_base}/v1/auth/oauth/{provider}/callback"

    resolved_redirect = redirect_uri or f"{FRONTEND_URL}/auth"

    # For link mode, pick up the user_id previously stored by prepare-link.
    link_user_id: Optional[int] = None
    if mode == "link":
        link_user_id = request.session.pop("link_user_id", None)
        request.session.pop("link_provider", None)

    state_token = encode_oauth_state(
        flow="auth",
        provider=provider,
        redirect_uri=resolved_redirect,
        mode=mode,
        user_id=link_user_id,
    )

    auth_url = prov.get_authorize_url(callback_url, state_token)
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/oauth/{provider}/callback")
async def oauth_callback(
    provider: str,
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    """Unified OAuth callback — single registered redirect URI per provider.

    Handles BOTH flows depending on what is encoded in the signed ``state``
    JWT produced at initiation time:

    * ``state.flow == "auth"``        → user login / account-linking
    * ``state.flow == "integration"`` → plugin connection (delegates to the
                                        plugin handler in plugins.py)

    Plugin logic is NOT duplicated here — this endpoint decodes the context
    and forwards execution to the existing plugin integration helper.
    """
    # ── 1. Decode & verify the signed state JWT ─────────────────────────
    fallback_redirect = f"{FRONTEND_URL}/auth"
    try:
        if not state:
            raise ValueError("Missing state parameter")
        state_data = decode_oauth_state(state)
    except jwt.ExpiredSignatureError:
        logger.warning("OAuth callback: state JWT expired for provider=%s", provider)
        return RedirectResponse(url=f"{fallback_redirect}?error=state_expired", status_code=302)
    except Exception as exc:
        logger.warning("OAuth callback: invalid state JWT for provider=%s: %s", provider, exc)
        return RedirectResponse(url=f"{fallback_redirect}?error=invalid_state", status_code=302)

    # Validate the provider hasn't been swapped in transit.
    if state_data.get("provider") != provider:
        logger.warning(
            "OAuth callback: state provider mismatch (expected=%s, got=%s)",
            provider,
            state_data.get("provider"),
        )
        return RedirectResponse(url=f"{fallback_redirect}?error=invalid_state", status_code=302)

    frontend_redirect = state_data.get("redirect_uri") or fallback_redirect
    flow = state_data.get("flow", "auth")

    # ── 2. Surface any IdP-level error ──────────────────────────────────
    if error:
        params = urlencode({"error": error})
        return RedirectResponse(url=f"{frontend_redirect}?{params}", status_code=302)

    if not code:
        return RedirectResponse(url=f"{frontend_redirect}?error=missing_code", status_code=302)

    api_base = (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
    callback_url = f"{api_base}/v1/auth/oauth/{provider}/callback"

    # ── 3a. Integration flow — delegate to plugin handler ───────────────
    if flow == "integration":
        plugin_id = state_data.get("plugin_id")
        org_id = state_data.get("org_id")

        if not plugin_id or not org_id:
            logger.error(
                "OAuth callback: integration flow missing plugin_id or org_id in state for provider=%s",
                provider,
            )
            return RedirectResponse(
                url=f"{frontend_redirect}?error=missing_integration_context",
                status_code=302,
            )

        # Import here to avoid circular imports; plugin logic stays in plugins.py.
        from api.v1.routes.plugins import _complete_plugin_oauth

        return await _complete_plugin_oauth(
            plugin_id=plugin_id,
            org_id=org_id,
            code=code,
            callback_url=callback_url,
            redirect_url=frontend_redirect,
        )

    # ── 3b. Auth flow — login or account-linking ─────────────────────────
    mode = state_data.get("mode", "login")

    try:
        prov = OAuthProviderRegistry.get(provider)
        if not prov:
            raise HTTPException(status_code=400, detail=f"Unknown provider: {provider}")

        token_data = await prov.exchange_code(code, callback_url)
        access_token = token_data.get("access_token", "")
        if not access_token:
            return RedirectResponse(url=f"{frontend_redirect}?error=no_access_token", status_code=302)

        user_info = await prov.get_user_info(access_token)
        email = user_info.get("email") or await prov.get_user_email(access_token)
        provider_user_id = str(user_info.get("id", ""))
        user_name = user_info.get("login") or user_info.get("name") or user_info.get("displayName") or ""

        if mode == "link":
            link_user_id = state_data.get("user_id")
            if link_user_id:
                AuthService.link_or_update_auth_account(
                    user_id=link_user_id,
                    email=email,
                    user_name=user_name,
                    provider=provider,
                    provider_user_id=provider_user_id,
                    access_token=access_token,
                    refresh_token=token_data.get("refresh_token"),
                    scopes=token_data.get("scope", ""),
                    provider_data=user_info,
                )
                params = urlencode({"linked": "true", "provider": provider})
                return RedirectResponse(url=f"{frontend_redirect}?{params}", status_code=302)

        existing_user = AuthService.get_user_by_provider(provider, provider_user_id)
        if not existing_user:
            existing_user = AuthService.get_user_by_email(email)

        if existing_user:
            user = existing_user
            AuthService.link_or_update_auth_account(
                user_id=user["id"],
                email=email,
                user_name=user_name,
                provider=provider,
                provider_user_id=provider_user_id,
                access_token=access_token,
                refresh_token=token_data.get("refresh_token"),
                scopes=token_data.get("scope", ""),
                provider_data=user_info,
            )
        else:
            user = AuthService.create_user(
                email=email,
                user_name=user_name,
                password=None,
                auth_provider=provider,
                default_role="Default Role",
            )
            AuthService.link_or_update_auth_account(
                user_id=user["id"],
                email=email,
                user_name=user_name,
                provider=provider,
                provider_user_id=provider_user_id,
                access_token=access_token,
                refresh_token=token_data.get("refresh_token"),
                scopes=token_data.get("scope", ""),
                provider_data=user_info,
            )

        token_payload = {
            "sub": str(user["id"]),
            "email": user.get("email", email),
            "user_name": user.get("user_name", user_name),
            "roles": user.get("roles", []),
        }

        memberships = OrganizationService.get_user_memberships(user["id"])
        for m in memberships or []:
            if m.is_active:
                org = OrganizationService.get_organization(m.organization_id)
                if org and org.status == "active":
                    token_payload["org_id"] = org.id
                    token_payload["org_role"] = m.role
                    _attach_repo_scopes(token_payload, None, org.id, user["id"])
                    break

        jwt_token = create_access_token(token_payload)

        params = urlencode(
            {
                "token": jwt_token,
                "email": user.get("email", email),
                "user_name": user.get("user_name", user_name),
                "user_id": str(user["id"]),
                "provider": provider,
            }
        )
        return RedirectResponse(url=f"{frontend_redirect}?{params}", status_code=302)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("OAuth auth callback failed for %s", provider)
        params = urlencode({"error": f"OAuth failed: {e}"})
        return RedirectResponse(url=f"{frontend_redirect}?{params}", status_code=302)


@router.get("/oauth/{provider}/config")
async def oauth_config(provider: str):
    """Check whether a provider's OAuth is configured."""
    prov = OAuthProviderRegistry.get(provider)
    configured = prov is not None and prov.is_configured()
    return {
        "provider": provider,
        "configured": configured,
    }


@router.post("/token/set")
async def set_token(request: Request, user: dict = Depends(get_current_user)):
    """Store a provider token in session (e.g. a manually-entered PAT)."""
    body = await request.json()
    token = body.get("token", "")
    provider = body.get("provider", "")
    if not token or not provider:
        raise HTTPException(status_code=400, detail="token and provider required")
    request.session[f"{provider}_access_token"] = token
    return {"message": f"{provider} token stored in session", "provider": provider}


# ────────────── Providers ──────────────


@router.get("/providers")
async def list_providers():
    """List available OAuth providers."""
    names = OAuthProviderRegistry.list_providers()
    return {
        "providers": [
            {
                "name": name,
                "display_name": name.replace("_", " ").title(),
                "login_url": f"/v1/auth/oauth/{name}/login",
            }
            for name in names
        ]
    }


@router.get("/providers/linked")
async def list_linked_providers(user: dict = Depends(get_current_user)):
    """List OAuth providers linked to the current user."""
    linked = AuthService.get_linked_providers(user["id"])
    return {"user_id": user["id"], "linked_providers": linked}


@router.delete("/providers/{provider}/unlink")
async def unlink_provider(provider: str, request: Request, user: dict = Depends(get_current_user)):
    """Unlink an OAuth provider from the current user."""
    try:
        result = AuthService.unlink_provider(user["id"], provider)
        # Clear session tokens for this provider
        for key in list(request.session.keys()):
            if provider in key:
                request.session.pop(key, None)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ────────────── SSO ──────────────


@router.get("/sso/login/{org_slug}")
async def sso_login(org_slug: str, redirect_uri: Optional[str] = Query(None)):
    """Initiate SSO login for an organization."""
    try:
        auth_url, state_id = SSOService.initiate_sso(org_slug, redirect_uri=redirect_uri)
        return RedirectResponse(url=auth_url, status_code=302)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sso/saml/callback")
async def saml_callback(request: Request):
    """Handle SAML ACS callback."""
    form = await request.form()
    saml_response = form.get("SAMLResponse", "")
    relay_state = form.get("RelayState", "")
    if not saml_response:
        raise HTTPException(status_code=400, detail="SAMLResponse required")
    try:
        user, token, redirect_uri = await SSOService.handle_saml_callback(
            saml_response=saml_response,
            relay_state=relay_state,
        )
        final = redirect_uri or f"{FRONTEND_URL}/auth/callback"
        sep = "&" if "?" in final else "?"
        return RedirectResponse(url=f"{final}{sep}token={token}", status_code=302)
    except ValueError as e:
        return RedirectResponse(url=f"{FRONTEND_URL}/auth/error?message={e}", status_code=302)


@router.get("/sso/saml/callback")
async def saml_callback_get(
    SAMLResponse: Optional[str] = Query(None),
    RelayState: str = Query(""),
):
    if not SAMLResponse:
        raise HTTPException(status_code=400, detail="SAMLResponse required")
    try:
        user, token, redirect_uri = await SSOService.handle_saml_callback(
            saml_response=SAMLResponse,
            relay_state=RelayState,
        )
        final = redirect_uri or f"{FRONTEND_URL}/auth/callback"
        sep = "&" if "?" in final else "?"
        return RedirectResponse(url=f"{final}{sep}token={token}", status_code=302)
    except ValueError as e:
        return RedirectResponse(url=f"{FRONTEND_URL}/auth/error?message={e}", status_code=302)


@router.get("/sso/{org_slug}/metadata")
async def sso_metadata(org_slug: str):
    org = SSOService.get_org_by_slug(org_slug)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    sso_config = SSOService.get_sso_config(org.id)
    if not sso_config or sso_config.provider != "saml":
        raise HTTPException(status_code=404, detail="SAML not configured")
    metadata = SAMLService.generate_sp_metadata(org_slug, sso_config.config)
    return Response(content=metadata, media_type="application/xml")


@router.get("/sso/oidc/callback")
async def oidc_callback(
    code: str = Query(...),
    state: str = Query(...),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
):
    if error:
        return RedirectResponse(url=f"{FRONTEND_URL}/auth/error?message={error_description or error}", status_code=302)
    try:
        user, token, redirect_uri = await SSOService.handle_oidc_callback(code=code, state_id=state)
        final = redirect_uri or f"{FRONTEND_URL}/auth/callback"
        sep = "&" if "?" in final else "?"
        return RedirectResponse(url=f"{final}{sep}token={token}", status_code=302)
    except ValueError as e:
        return RedirectResponse(url=f"{FRONTEND_URL}/auth/error?message={e}", status_code=302)


@router.get("/sso/status/{org_slug}")
async def sso_status(org_slug: str):
    org = SSOService.get_org_by_slug(org_slug)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    sso_config = SSOService.get_sso_config(org.id)
    if not sso_config or not sso_config.enabled:
        return {"enabled": False, "organization": org_slug}
    return {
        "enabled": True,
        "organization": org_slug,
        "provider": sso_config.provider,
        "login_url": f"/v1/auth/sso/login/{org_slug}",
    }


@router.get("/sso/discover")
async def sso_discover(email: str = Query(...)):
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email format")
    domain = email.split("@")[-1].lower()
    from database.db import SessionLocal
    from database.models import Organization, OrgSSOConfig

    with SessionLocal() as db:
        configs = db.query(OrgSSOConfig).filter(OrgSSOConfig.enabled == True).all()
        for cfg in configs:
            whitelist = cfg.domain_whitelist or []
            if domain in [d.lower() for d in whitelist]:
                org = db.query(Organization).filter(Organization.id == cfg.organization_id).first()
                if org:
                    return {
                        "sso_available": True,
                        "organization": org.slug,
                        "organization_name": org.display_name or org.name,
                        "provider": cfg.provider,
                        "login_url": f"/v1/auth/sso/login/{org.slug}",
                    }
    return {"sso_available": False, "message": "No SSO configuration found for this email domain"}


# ────────────── Profile & Session ──────────────


class UpdateProfileRequest(BaseModel):
    user_name: Optional[str] = None


@router.patch("/me")
async def update_profile(req: UpdateProfileRequest, current_user: dict = Depends(get_current_user)):
    if not req.user_name:
        raise HTTPException(status_code=400, detail="user_name is required")
    updated = AuthService.update_user_profile(user_id=current_user["id"], user_name=req.user_name)
    if not updated:
        raise HTTPException(status_code=404, detail="User not found")
    return {"message": "Profile updated successfully", "user": updated}


@router.get("/me")
async def get_current_user_info(user: dict = Depends(get_current_user)):
    permissions: dict = {}
    response = {
        "user": {
            "id": user["id"],
            "email": user["email"],
            "user_name": user["user_name"],
            "roles": user["roles"],
            "permissions": permissions,
            "is_active": user.get("is_active", True),
            "is_verified": user.get("is_verified", False),
            "platform_role": user.get("platform_role"),
            "must_change_password": user.get("must_change_password", False),
        }
    }

    if user.get("org_id"):
        response["user"]["org_id"] = user["org_id"]
        response["user"]["org_role"] = user.get("org_role")
        org = OrganizationService.get_organization(user["org_id"])
        if org:
            response["user"]["org_name"] = org.display_name or org.name
            response["user"]["org_logo"] = org.logo_url
            perms = OrganizationService.get_role_permissions(user["org_id"], user.get("org_role"))
            if perms:
                response["user"]["org_permissions"] = perms
        try:
            repo_claims = OrganizationService.get_repo_access_claims(user["org_id"], user["id"])
            response["user"]["repo_scopes"] = repo_claims.get("repo_scopes") or []
            response["user"]["repo_access_mode"] = repo_claims.get("repo_access_mode", "all")
        except Exception:
            logger.debug("repo_scopes /me lookup failed", exc_info=True)
            response["user"]["repo_scopes"] = []
            response["user"]["repo_access_mode"] = "all"
    else:
        memberships = OrganizationService.get_user_memberships(user["id"])
        if memberships:
            primary = None
            for m in memberships:
                if m.is_active:
                    org_check = OrganizationService.get_organization(m.organization_id)
                    if org_check and org_check.status == "active":
                        if m.role == "owner":
                            primary = m
                            break
                        elif not primary:
                            primary = m
            if primary:
                org = OrganizationService.get_organization(primary.organization_id)
                if org and org.status == "active":
                    response["user"]["org_id"] = org.id
                    response["user"]["org_role"] = primary.role
                    response["user"]["org_name"] = org.display_name or org.name
                    response["user"]["org_logo"] = org.logo_url
                    perms = OrganizationService.get_role_permissions(org.id, primary.role)
                    if perms:
                        response["user"]["org_permissions"] = perms

    all_memberships = OrganizationService.get_user_memberships(user["id"])
    if all_memberships:
        active_orgs = []
        for m in all_memberships:
            if m.is_active:
                org_check = OrganizationService.get_organization(m.organization_id)
                if org_check and org_check.status == "active":
                    active_orgs.append(
                        {
                            "id": m.organization_id,
                            "name": org_check.name,
                            "display_name": org_check.display_name,
                            "slug": org_check.slug,
                            "role": m.role,
                            "is_active": m.is_active,
                            "logo_url": org_check.logo_url,
                        }
                    )
        if active_orgs:
            response["user"]["organizations"] = active_orgs
    return response


@router.get("/me/permissions")
async def get_permissions(user: dict = Depends(get_current_user)):
    platform_permissions: dict = {}
    org_permissions = {}
    if user.get("org_id"):
        org_permissions = OrganizationService.get_member_permissions(user["org_id"], user["id"])
        from core.constants import filter_permissions_by_features

        org = OrganizationService.get_organization(user["org_id"])
        if org:
            org_features = getattr(org, "features", None) or {}
            org_permissions = filter_permissions_by_features(org_permissions, org_features)
    return {"platform_permissions": platform_permissions, "org_permissions": org_permissions}


# ────────────── Org Context Switching ──────────────


@router.post("/switch-org")
async def switch_organization(req: SwitchOrgRequest, user: dict = Depends(get_current_user)):
    org = OrganizationService.get_organization_by_slug(req.org_slug)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    member = OrganizationService.get_member(org.id, user["id"])
    if not member or not member.is_active:
        raise HTTPException(status_code=403, detail="You are not a member of this organization")
    switch_payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "user_name": user["user_name"],
        "roles": user["roles"],
        "org_id": org.id,
        "org_role": member.role,
    }
    _attach_repo_scopes(switch_payload, None, org.id, user["id"])
    token = create_access_token(switch_payload)
    return {
        "message": "Switched organization",
        "token": token,
        "organization": {
            "id": org.id,
            "name": org.name,
            "display_name": org.display_name,
            "slug": org.slug,
            "role": member.role,
        },
    }


@router.post("/leave-org")
async def leave_org(user: dict = Depends(get_current_user)):
    token = create_access_token(
        {
            "sub": str(user["id"]),
            "email": user["email"],
            "user_name": user["user_name"],
            "roles": user["roles"],
        }
    )
    return {"message": "Left organization context", "token": token}


@router.get("/my-organizations")
async def list_my_organizations(user: dict = Depends(get_current_user)):
    orgs = OrganizationService.list_organizations(user_id=user["id"])
    return {
        "organizations": [
            {"id": o.id, "name": o.name, "display_name": o.display_name, "slug": o.slug, "logo_url": o.logo_url}
            for o in orgs
        ]
    }


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return {"message": "Logged out successfully"}
