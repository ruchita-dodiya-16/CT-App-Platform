"""
Organization-scoped RBAC with FastAPI dependencies.

All access is org-scoped. Users without an organization get a 403 on
protected routes and must complete onboarding first.

Authentication accepts two token formats transparently:
  1. Standard JWT (Authorization: Bearer eyJ...)
  2. Opaque API key (Authorization: Bearer ct_sk_...)
     Resolved via Redis → cached JWT → decoded normally.
"""

from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.constants import JWT_ALGORITHM, JWT_SECRET
from services.api_key_service import is_api_key, resolve_api_key

# ---------------------------------------------------------------------------
# User-friendly permission activity descriptions.
# Maps (resource, action) tuples to human-readable phrases used in 403 errors
# so that internal RBAC identifiers are never exposed to end users.
# ---------------------------------------------------------------------------
PERMISSION_FRIENDLY_NAMES: dict[tuple[str, str], str] = {
    ("organization", "read"): "view organization details",
    ("organization", "write"): "update organization settings",
    ("organization", "delete"): "delete the organization",
    ("organization", "manage"): "manage the organization",
    ("members", "read"): "view members",
    ("members", "write"): "update member roles",
    ("members", "invite"): "invite members",
    ("members", "delete"): "remove members",
    ("roles", "read"): "view roles",
    ("roles", "write"): "manage roles",
    ("roles", "delete"): "delete roles",
    ("repositories", "read"): "view repositories",
    ("repositories", "write"): "manage repositories",
    ("repositories", "delete"): "delete repositories",
    ("repositories", "onboard"): "onboard repositories",
    ("governance", "read"): "view governance policies",
    ("governance", "write"): "manage governance policies",
    ("governance", "delete"): "delete governance policies",
    ("governance", "analyze"): "run governance analysis",
    ("plugins", "read"): "view integrations",
    ("plugins", "write"): "manage integrations",
    ("plugins", "admin"): "administer integrations",
    ("plugins", "connect"): "connect integrations",
    ("plugins", "disconnect"): "disconnect integrations",
    ("settings", "read"): "view settings",
    ("settings", "write"): "update settings",
    ("billing", "read"): "view billing",
    ("billing", "write"): "manage billing",
    ("sso", "read"): "view SSO configuration",
    ("sso", "write"): "manage SSO configuration",
    ("audit", "read"): "view audit logs",
    ("audit", "export"): "export audit logs",
    ("api_keys", "read"): "view API keys",
    ("api_keys", "write"): "manage API keys",
    ("api_keys", "delete"): "delete API keys",
    ("documents", "read"): "view documents",
    ("documents", "write"): "manage documents",
    ("documents", "delete"): "delete documents",
    ("documents:project", "read"): "view project documents",
    ("documents:project", "write"): "manage project documents",
    ("documents:project", "delete"): "delete project documents",
    ("rate_limits", "read"): "view rate limits",
    ("rate_limits", "write"): "manage rate limits",
    ("projects", "read"): "view projects",
    ("projects", "write"): "create or edit projects",
    ("projects", "delete"): "delete projects",
    ("caa", "read"): "view code analysis results",
    ("caa", "write"): "manage code analysis",
    ("caa", "run"): "run code analysis",
    ("pea", "read"): "view prompt enrichment results",
    ("pea", "write"): "manage prompt enrichment",
    ("pea", "run"): "run prompt enrichment",
    ("taa", "read"): "view threat analysis results",
    ("taa", "write"): "manage threat analysis",
    ("taa", "run"): "run threat analysis",
    ("triage", "read"): "view triage results",
    ("triage", "write"): "manage triage",
    ("triage", "run"): "run triage",
    ("triage", "admin"): "administer triage",
    ("project_analysis", "read"): "view project analysis results",
    ("project_analysis", "write"): "manage project analysis",
    ("project_analysis", "run"): "run project analysis",
    ("integration", "read"): "view integrations",
    ("integration", "write"): "manage integrations",
    ("integration", "admin"): "administer integrations",
    ("integration:ticket", "write"): "create integration tickets",
    ("api", "read"): "view API access",
    ("api", "write"): "manage API access",
    ("chat", "read"): "view chat",
    ("chat", "write"): "send chat messages",
    ("sca_intelligence", "use"): "use SCA intelligence",
}


def _permission_message(resource: str, action: str) -> str:
    """Return a user-friendly 403 message for a missing permission."""
    activity = PERMISSION_FRIENDLY_NAMES.get((resource, action))
    if activity:
        return f"Missing required permission to {activity}"
    return "Missing required permission to perform this action"


from services.auth_service import AuthService

security = HTTPBearer()


def decode_jwt(token: str) -> dict:
    """Decode and verify JWT token."""
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def _resolve_token(raw_token: str) -> dict:
    """
    Resolve a bearer token to a JWT payload.

    If the token is an opaque API key (ct_sk_...), look up the
    backing JWT in Redis first. Otherwise decode as JWT directly.
    """
    if is_api_key(raw_token):
        jwt_token = resolve_api_key(raw_token)
        if not jwt_token:
            raise HTTPException(
                status_code=401,
                detail="API key expired or revoked",
            )
        return decode_jwt(jwt_token)
    return decode_jwt(raw_token)


# ── Core user dependency ─────────────────────────────


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict:
    """
    Returns authenticated user dict with org context.

    Accepts both JWT and ct_sk_ API keys transparently.

    Returned keys: id, email, user_name, is_active, is_verified,
    org_id (nullable), org_role (nullable).
    """
    payload = _resolve_token(credentials.credentials)

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    user = AuthService.get_user_by_id(int(user_id))
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not user.get("is_active"):
        raise HTTPException(status_code=403, detail="Account is inactive")

    if payload.get("org_id"):
        user["org_id"] = payload["org_id"]
        org_role = payload.get("org_role")
        if not org_role:
            # org_role absent from JWT — look up the live membership role
            try:
                from services.organization_service import OrganizationService

                for m in OrganizationService.get_user_memberships(user["id"]):
                    if m.organization_id == payload["org_id"] and m.is_active:
                        org_role = m.role
                        break
            except Exception:
                pass
        user["org_role"] = org_role
    else:
        _attach_default_org(user)

    return user


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(HTTPBearer(auto_error=False)),
) -> Optional[dict]:
    """Returns user if authenticated, None otherwise."""
    if not credentials:
        return None
    try:
        payload = _resolve_token(credentials.credentials)
        uid = payload.get("sub")
        if uid:
            user = AuthService.get_user_by_id(int(uid))
            if user and user.get("is_active"):
                if payload.get("org_id"):
                    user["org_id"] = payload["org_id"]
                    user["org_role"] = payload.get("org_role")
                else:
                    _attach_default_org(user)
                return user
    except Exception:
        pass
    return None


# ── Org-scoped permission helpers ────────────────────


class OrgMemberContext:
    """Context returned by org permission dependencies."""

    def __init__(self, user: dict, member, org_id: int):
        self.user = user
        self.member = member
        self.org_id = org_id
        self.user_id = user["id"]
        self.role = member.role
        self.is_active = member.is_active

    def __getitem__(self, key):
        if key == "id":
            return self.user_id
        if key == "org_id":
            return self.org_id
        if key == "org_role":
            return self.role
        return self.user.get(key)

    def get(self, key, default=None):
        try:
            val = self[key]
        except KeyError:
            return default
        return val if val is not None else default


def has_permission(user: dict, permission: str) -> bool:
    """
    Platform-level permission check (legacy "resource:action" strings).

    Platform Role rows are removed; org RBAC is enforced via require_org_permission.
    """
    return False


def require_authenticated():
    """Dependency: any valid JWT (same as get_current_user)."""
    return get_current_user


def require_permissions(_permissions: list[str]):
    """
    Dependency: valid JWT. Permission strings are informational only; platform
    Role-based checks were removed in favor of org RBAC (require_org_permission).
    """

    def checker(user: dict = Depends(get_current_user)) -> dict:
        return user

    return checker


def require_not_ct_team():
    """Block users whose token includes CT* platform roles (use platform-admin routes)."""

    def checker(user: dict = Depends(get_current_user)) -> dict:
        roles = user.get("roles") or []
        if set(roles) & {"CTAdmin", "CTSales", "CTSupport"}:
            raise HTTPException(
                status_code=403,
                detail="CT team accounts must use the platform admin API",
            )
        return user

    return checker


def require_org(user: dict = Depends(get_current_user)) -> dict:
    """Require the user to have an active org context."""
    if not user.get("org_id"):
        raise HTTPException(
            status_code=403,
            detail="Organization required. Complete onboarding first.",
        )
    return user


def require_org_permission(resource: str, action: str, org_id_param: str = "org_id"):
    """
    Dependency factory: require org membership + specific permission.

    Permissions are read from the org_roles JSON permissions field.
    Format: {"governance": ["read", "write"], "settings": ["read"]}

    Usage::

        @router.post("/{org_id}/policies")
        async def create_policy(
            org_id: int,
            ctx = Depends(require_org_permission("governance", "write"))
        ):
            ...
    """
    from fastapi import Request

    from services.organization_service import OrganizationService

    def checker(request: Request, user: dict = Depends(get_current_user)) -> OrgMemberContext:
        org_id = request.path_params.get(org_id_param)
        if not org_id:
            org_id = user.get("org_id")
        if not org_id:
            raise HTTPException(status_code=403, detail="Organization required")
        org_id = int(org_id)

        member = OrganizationService.get_member(org_id, user["id"])
        if not member or not member.is_active:
            raise HTTPException(status_code=403, detail="Not a member of this organization")

        if not OrganizationService.check_permission(org_id, user["id"], resource, action):
            raise HTTPException(
                status_code=403,
                detail=_permission_message(resource, action),
            )

        return OrgMemberContext(user, member, org_id)

    return checker


def require_org_role(roles: list[str], org_id_param: str = "org_id"):
    """Dependency factory: require specific org role(s)."""
    from fastapi import Request

    from services.organization_service import OrganizationService

    def checker(request: Request, user: dict = Depends(get_current_user)) -> OrgMemberContext:
        org_id = request.path_params.get(org_id_param)
        if not org_id:
            org_id = user.get("org_id")
        if not org_id:
            raise HTTPException(status_code=403, detail="Organization required")
        org_id = int(org_id)

        member = OrganizationService.get_member(org_id, user["id"])
        if not member or not member.is_active:
            raise HTTPException(status_code=403, detail="Not a member of this organization")
        if member.role not in roles:
            raise HTTPException(
                status_code=403,
                detail="You don't have the required role to perform this action",
            )

        return OrgMemberContext(user, member, org_id)

    return checker


def require_org_member(org_id_param: str = "org_id"):
    """Dependency factory: require org membership (any role)."""
    from fastapi import Request

    from services.organization_service import OrganizationService

    def checker(request: Request, user: dict = Depends(get_current_user)) -> OrgMemberContext:
        org_id = request.path_params.get(org_id_param)
        if not org_id:
            org_id = user.get("org_id")
        if not org_id:
            raise HTTPException(status_code=403, detail="Organization required")
        org_id = int(org_id)

        member = OrganizationService.get_member(org_id, user["id"])
        if not member or not member.is_active:
            raise HTTPException(status_code=403, detail="Not a member of this organization")

        return OrgMemberContext(user, member, org_id)

    return checker


def require_org_feature(feature_key: str):
    """Block requests when a feature is disabled for the user's org."""

    def checker(user: dict = Depends(get_current_user)) -> dict:
        org_id = user.get("org_id")
        if org_id:
            from services.organization_service import OrganizationService

            org = OrganizationService.get_organization(org_id)
            if org:
                features = getattr(org, "features", None) or {}
                if features.get(feature_key) is False:
                    raise HTTPException(
                        status_code=403,
                        detail="This feature is not available for your organization",
                    )
        return user

    return checker


require_org_role_jwt = require_org_role


# ── Repo RBAC (Phase H / §4.4) ───────────────────────


def require_repo_access(
    *,
    repo_param: str | None = None,
    change_param: str | None = None,
    body_key: str | None = None,
    path_param: str = "repo_name",
):
    """FastAPI dependency factory: enforce repo allowlist for the resolved repo.

    Resolution order for the repo slug (``owner/repo``):

    * ``repo_param`` — path param holding an ``OrgRepository.id`` (looked up).
    * ``change_param`` — path param holding a Brain ``change_id`` (best-effort
      lookup via platform tables / placeholder slug).
    * ``body_key`` — JSON body field (e.g. ``repo_name`` on POST payloads).
    * ``path_param`` — direct ``owner/repo`` path segment (default
      ``repo_name``).
    """
    async def checker(
        request: Request,
        user: dict = Depends(get_current_user),
    ) -> dict:
        repo_name = await _resolve_repo_name_for_access(
            request=request,
            user=user,
            repo_param=repo_param,
            change_param=change_param,
            body_key=body_key,
            path_param=path_param,
        )
        _enforce_user_repo_access(user, repo_name)
        return {"repo_name": repo_name} if repo_name else {}

    return checker


# ── Internal helpers ─────────────────────────────────


def _repo_access_context(user: dict) -> tuple[str, list[str]]:
    """Return ``(repo_access_mode, repo_scopes)`` for the caller."""
    mode = user.get("repo_access_mode")
    scopes = user.get("repo_scopes")
    if mode is None and scopes is None:
        org_id = user.get("org_id")
        user_id = user.get("id")
        if org_id and user_id:
            from services.organization_service import OrganizationService

            claims = OrganizationService.get_repo_access_claims(int(org_id), int(user_id))
            mode = claims.get("repo_access_mode") or "all"
            scopes = claims.get("repo_scopes") or []
        else:
            return "all", []
    return str(mode or "all").lower(), [str(r) for r in (scopes or [])]


def _has_implicit_repo_all_access(user: dict) -> bool:
    role = (user.get("org_role") or user.get("role") or "").strip().lower()
    return role in {"owner", "admin", "manager", "service", "system"}


def _enforce_user_repo_access(user: dict, repo_name: str | None) -> None:
    if not repo_name:
        return
    if _has_implicit_repo_all_access(user):
        return
    mode, scopes = _repo_access_context(user)
    if mode != "allowlist":
        return
    allowed = {r.lower() for r in scopes}
    if str(repo_name).lower() in allowed:
        return
    org_id = user.get("org_id")
    user_id = user.get("id")
    if org_id and user_id:
        from services.organization_service import OrganizationService

        if OrganizationService.user_can_access_repo(int(org_id), int(user_id), repo_name):
            return
    raise HTTPException(
        status_code=403,
        detail=f"You do not have access to repository {repo_name}",
    )


async def _resolve_repo_name_for_access(
    *,
    request: Request,
    user: dict,
    repo_param: str | None,
    change_param: str | None,
    body_key: str | None,
    path_param: str,
) -> str | None:
    path_params = request.path_params or {}

    if repo_param:
        raw_repo_id = path_params.get(repo_param)
        org_id = user.get("org_id")
        if raw_repo_id is not None and org_id:
            try:
                return _repo_name_from_repo_id(int(org_id), int(raw_repo_id))
            except (TypeError, ValueError):
                return None
        return None

    if change_param:
        change_id = path_params.get(change_param)
        org_id = user.get("org_id")
        if change_id and org_id:
            return _repo_name_from_change_id(int(org_id), str(change_id))
        return None

    if body_key:
        try:
            body = await request.json()
        except Exception:
            body = None
        if isinstance(body, dict):
            value = body.get(body_key)
            if value is not None and str(value).strip():
                return str(value).strip()
        return None

    raw = path_params.get(path_param)
    if raw is None or str(raw).strip() == "":
        return None
    return str(raw).strip()


def _repo_name_from_repo_id(org_id: int, repo_id: int) -> str | None:
    from database.db import SessionLocal
    from database.models.organization_models import OrgRepository

    with SessionLocal() as db:
        repo = (
            db.query(OrgRepository)
            .filter(
                OrgRepository.id == repo_id,
                OrgRepository.organization_id == org_id,
            )
            .first()
        )
        return repo.full_name if repo else None


def _repo_name_from_change_id(org_id: int, change_id: str) -> str | None:
    from database.db import SessionLocal
    from database.models.governance_models import VerificationAdvisory
    from database.models.pr_analysis_models import PRAnalysisRun

    with SessionLocal() as db:
        advisory = (
            db.query(VerificationAdvisory)
            .filter(
                VerificationAdvisory.org_id == org_id,
                VerificationAdvisory.change_id == change_id,
            )
            .order_by(VerificationAdvisory.id.desc())
            .first()
        )
        if advisory and advisory.pr_run_id:
            run = db.query(PRAnalysisRun).filter(PRAnalysisRun.id == advisory.pr_run_id).first()
            if run and run.repo_full_name:
                return run.repo_full_name

    if change_id.startswith("pr-"):
        slug = change_id[3:]
        repo_part, _, pr_num = slug.rpartition("-")
        if repo_part and pr_num.isdigit():
            return repo_part
    return None


def _attach_default_org(user: dict) -> None:
    """Resolve org context from the user's first active membership."""
    from services.organization_service import OrganizationService

    memberships = OrganizationService.get_user_memberships(user["id"])
    for m in memberships:
        if not m.is_active:
            continue
        org = OrganizationService.get_organization(m.organization_id)
        if org and org.status == "active":
            user["org_id"] = org.id
            user["org_role"] = m.role
            return
