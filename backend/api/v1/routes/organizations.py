"""
Organization API Routes - Multi-tenant organization management endpoints.

NOTE: Organization creation is ONLY available through the Platform Admin Panel.
Regular users can only view organizations they are members of.

IMPORTANT: CT Team members (CTAdmin, CTSales, CTSupport) should NOT use these endpoints.
They must use /platform-admin/* routes and demo login for organization access.

Provides endpoints for:
- Organization read/update (for members)
- Member management
- Group management
- Role management
- Settings and SSO configuration

Permission Dependencies:
- require_org_member() - just need to be a member
- require_org_permission("resource", "action") - need specific org permission
- require_org_role(["owner"]) - need specific org role
- require_not_ct_team() - block CT team from regular routes
- require_authenticated() - just need to be logged in
"""

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.v1.schemas.organization import (
    AddGroupMemberRequest,
    AssignRoleRequest,
    CreateGroupRequest,
    CreateRoleRequest,
    InviteMemberRequest,
    SSOConfigRequest,
    UpdateGroupRequest,
    UpdateMemberRequest,
    UpdateOrgRequest,
    UpdateRoleRequest,
)
from database.db import get_db_session
from database.models.organization_models import OrgRepository
from services.organization_service import OrganizationService
from services.rbac import (
    OrgMemberContext,
    get_current_user,
    has_permission,
    require_authenticated,
    require_not_ct_team,
    require_org_member,
    require_org_permission,
)
from services.usage_service import UsageService

router = APIRouter(prefix="/organizations", tags=["Organizations"])


def _repo_to_dict(repo: OrgRepository) -> Dict[str, Any]:
    return {
        "id": repo.id,
        "provider": repo.provider,
        "owner": repo.owner,
        "name": repo.name,
        "full_name": repo.full_name,
        "visibility": repo.visibility,
        "default_branch": repo.default_branch,
        "status": repo.status,
    }


def _enforce_read_with_actions(permissions: Dict[str, list]) -> Dict[str, list]:
    """Ensure 'read' is present in any category that has other actions."""
    for cat, actions in permissions.items():
        if isinstance(actions, list) and len(actions) > 0:
            has_non_read = any(a != "read" for a in actions)
            if has_non_read and "read" not in actions:
                actions.append("read")
    return permissions


# ========== Additional Request Models (not in schemas) ==========


class UpdateSettingsRequest(BaseModel):
    """Request to update organization settings."""

    settings: Dict[str, Any]


# ========== Organization Endpoints ==========


class CreateOrgRequest(BaseModel):
    """Self-service organization creation."""

    name: str
    slug: str
    description: Optional[str] = None


@router.post("", status_code=201)
async def create_organization(
    body: CreateOrgRequest,
    user: dict = Depends(require_authenticated()),
):
    """
    Self-service organization creation for authenticated users.

    Creates a new business organization with the caller as owner.
    The Free plan subscription is auto-assigned.
    """
    import re

    slug = re.sub(r"[^a-z0-9-]", "", body.slug.lower().strip())
    if not slug:
        raise HTTPException(status_code=400, detail="Invalid slug")

    try:
        org = OrganizationService.create_organization(
            name=body.name,
            slug=slug,
            owner_user_id=user["id"],
            description=body.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "display_name": org.display_name,
        "description": org.description,
        "status": org.status,
    }


@router.get("")
async def list_organizations(
    user: dict = Depends(require_not_ct_team()),
    limit: int = Query(default=50, le=100),
    offset: int = Query(default=0, ge=0),
):
    """
    List organizations for regular users.

    **Requires:** Authenticated user (non-CT team)

    - Regular users: See only organizations they are a member of
    - CT team members: Should use /platform-admin/organizations instead
    """
    orgs = OrganizationService.list_organizations(
        user_id=user["id"],
        limit=limit,
        offset=offset,
    )
    return {
        "organizations": [
            {
                "id": org.id,
                "name": org.name,
                "slug": org.slug,
                "display_name": org.display_name,
                "subscription_tier": org.subscription_tier,
                "status": org.status,
            }
            for org in orgs
        ]
    }


@router.get("/{org_id}")
async def get_organization(org_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get organization details.

    **Requires:** Organization membership
    """
    org = OrganizationService.get_organization(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    return {
        "organization": {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "display_name": org.display_name,
            "description": org.description,
            "logo_url": org.logo_url,
            "status": org.status,
            "subscription_tier": org.subscription_tier,
            "settings": org.settings,
            "features": org.features,
            "created_at": org.created_at.isoformat(),
        },
        "member_role": ctx.role,
    }


@router.patch("/{org_id}")
async def update_organization(
    org_id: int, req: UpdateOrgRequest, ctx: OrgMemberContext = Depends(require_org_permission("organization", "write"))
):
    """
    Update organization details.

    **Requires:** Organization permission `organization:write`
    """
    updates = req.model_dump(exclude_unset=True)
    org = OrganizationService.update_organization(org_id, updates)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    return {"message": "Organization updated", "organization": {"id": org.id}}


@router.delete("/{org_id}")
async def delete_organization(org_id: int, user: dict = Depends(get_current_user)):
    """
    Delete (archive) an organization.

    **Requires:** One of:
    - Organization owner role
    - Platform Admin with `organizations:delete` permission
    """
    # Check platform admin permission first
    if has_permission(user, "organizations:delete"):
        success = OrganizationService.delete_organization(org_id)
        if not success:
            raise HTTPException(status_code=404, detail="Organization not found")
        return {"message": "Organization archived"}

    # Otherwise, check if user is the owner
    member = OrganizationService.get_member(org_id, user["id"])
    if not member:
        raise HTTPException(status_code=403, detail="Not a member of this organization")
    if member.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner or platform admin can delete the organization")

    success = OrganizationService.delete_organization(org_id)
    if not success:
        raise HTTPException(status_code=404, detail="Organization not found")

    return {"message": "Organization archived"}


# ========== Member Endpoints ==========


@router.get("/{org_id}/members")
async def list_members(
    org_id: int,
    ctx: OrgMemberContext = Depends(require_org_member()),
    role: Optional[str] = None,
):
    """
    List organization members with their group assignments.

    **Requires:** Organization membership
    """
    members = OrganizationService.list_members(org_id, role=role)

    # Fetch org usage (monthly and daily) for per-member breakdown
    org_usage_monthly = UsageService.get_org_usage(org_id, "monthly")
    org_usage_daily = UsageService.get_org_usage(org_id, "daily")
    monthly_by_user = {b["user_id"]: b["cost_usd"] for b in org_usage_monthly.get("by_member", [])}
    daily_by_user = {b["user_id"]: b["cost_usd"] for b in org_usage_daily.get("by_member", [])}

    # Org's effective monthly limit (for members without custom limits)
    from services.platform_admin_service import PlatformAdminService

    org_sub = PlatformAdminService.get_org_subscription(org_id)
    org_effective_monthly_limit = (org_sub or {}).get("effective_monthly_limit")

    result = []
    for m in members:
        # Get group IDs this member belongs to
        group_ids = OrganizationService.get_member_group_ids(m.id)

        # Check if member uses group-based permissions
        use_groups = m.settings.get("use_groups", False) if m.settings else False

        # Per-member usage (from org usage by_member)
        monthly_usd = monthly_by_user.get(m.user_id, 0.0)
        daily_usd = daily_by_user.get(m.user_id, 0.0)
        usage_limits = OrganizationService.get_member_usage_limits(org_id, m.user_id)
        # Use member's custom limit if set, else org's effective monthly limit
        monthly_limit = (usage_limits or {}).get("monthly_limit_usd")
        if monthly_limit is None and org_effective_monthly_limit is not None:
            monthly_limit = org_effective_monthly_limit
        percent = (monthly_usd / monthly_limit * 100) if monthly_limit and monthly_limit > 0 else 0.0

        result.append(
            {
                "id": m.id,
                "user_id": m.user_id,
                "email": m.user.email if m.user else None,
                "user_name": m.user.user_name if m.user else None,
                "role": m.role,
                "is_active": m.is_active,
                "joined_at": m.joined_at.isoformat(),
                "group_ids": group_ids,
                "use_groups": use_groups,
                "auth_provider": m.user.auth_provider if m.user else None,
                "two_factor_enabled": getattr(m.user, "two_factor_enabled", False) if m.user else False,
                "current_usage": {
                    "monthly_usd": monthly_usd,
                    "daily_usd": daily_usd,
                    "percent": round(percent, 1),
                },
                "usage_limits": usage_limits,
            }
        )
    return {"members": result}


@router.post("/{org_id}/members/invite")
async def invite_member(
    org_id: int, req: InviteMemberRequest, ctx: OrgMemberContext = Depends(require_org_permission("members", "invite"))
):
    """
    Invite a user to join the organization.

    If auth_provider and password/generate_password are provided, the user will be
    created immediately and added as a member. The password will be returned if generated.

    **Requires:** Organization permission `members:invite`
    """
    # Enforce role hierarchy: inviter can only assign roles at their level or below
    ROLE_HIERARCHY = ["owner", "admin", "manager", "developer", "viewer", "guest"]
    acting_role = ctx.member.role if ctx.member else None
    acting_idx = ROLE_HIERARCHY.index(acting_role) if acting_role in ROLE_HIERARCHY else len(ROLE_HIERARCHY)
    target_idx = ROLE_HIERARCHY.index(req.role) if req.role in ROLE_HIERARCHY else -1
    if target_idx < 0 or target_idx < acting_idx:
        raise HTTPException(status_code=403, detail="You don't have permission to assign this role")

    # Seat-limit and email-domain enforcement is now handled inside
    # OrganizationService.create_invitation, so the route only needs to catch
    # ValueError (raised by the service) and surface it as a 400.

    try:
        invitation, user_info = OrganizationService.create_invitation(
            org_id=org_id,
            email=req.email,
            role=req.role,
            invited_by=ctx.user_id,
            auth_provider=req.auth_provider,
            password=req.password,
            generate_password=req.generate_password,
            user_name=req.user_name,
        )

        response = {
            "message": "Member added successfully" if user_info and user_info.get("created") else "Invitation sent",
            "invitation": {
                "id": invitation.id,
                "email": invitation.email,
                "role": invitation.role,
                "expires_at": invitation.expires_at.isoformat(),
                "token": invitation.token,
            },
        }

        # Include user info if user was created
        if user_info:
            response["user"] = {
                "user_id": user_info.get("user_id"),
                "created": user_info.get("created", False),
            }
            # Include password if it was generated
            if "password" in user_info:
                response["password"] = user_info["password"]

        # Fire notification if requested
        if req.notify_via == "slack" and req.notify_target:
            try:
                from tasks.notification_tasks import send_slack_message

                org_name = ""
                with get_db_session() as db:
                    from database.models.organization_models import Organization

                    org_obj = db.query(Organization).filter(Organization.id == org_id).first()
                    org_name = org_obj.name if org_obj else f"Org #{org_id}"
                send_slack_message.delay(
                    org_id,
                    req.notify_target,
                    f"🔔 You've been invited to join *{org_name}* as *{req.role}*.\n"
                    f"Invitation sent to `{req.email}`. Check your email or ask your admin for the join link.",
                )
                response["notification"] = {"via": "slack", "target": req.notify_target, "status": "queued"}
            except Exception:
                response["notification"] = {"via": "slack", "target": req.notify_target, "status": "failed"}

        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/invitations/{token}")
async def get_invitation(token: str):
    """
    Get invitation details by token.

    This endpoint does not require authentication, allowing users to view
    invitation details before logging in.
    """
    try:
        invitation = OrganizationService.get_invitation_by_token(token)
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")

        # Check if expired (only applies to non-accepted invitations)
        is_expired = invitation.expires_at < datetime.utcnow()
        is_accepted = bool(invitation.accepted_at)

        # Return invitation details even when already accepted or expired so the
        # frontend can show a contextual message (e.g. "Already joined — go to
        # dashboard") instead of a generic error page.
        org = OrganizationService.get_organization(invitation.organization_id)

        return {
            "invitation": {
                "id": invitation.id,
                "email": invitation.email,
                "role": invitation.role,
                "expires_at": invitation.expires_at.isoformat(),
                "created_at": invitation.created_at.isoformat() if invitation.created_at else None,
                "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
                "is_expired": is_expired,
                "is_accepted": is_accepted,
            },
            "organization": {
                "id": org.id if org else None,
                "name": org.name if org else None,
                "display_name": org.display_name if org else None,
                "slug": org.slug if org else None,
            }
            if org
            else None,
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to retrieve invitation details")


@router.post("/invitations/{token}/accept")
async def accept_invitation(token: str, user: dict = Depends(require_authenticated())):
    """
    Accept an organization invitation.

    **Requires:** Authenticated user
    """
    try:
        member = OrganizationService.accept_invitation(token=token, user_id=user["id"])

        # Get organization details for redirect
        org = OrganizationService.get_organization(member.organization_id)

        return {
            "message": "Invitation accepted",
            "member": {
                "organization_id": member.organization_id,
                "role": member.role,
            },
            "organization": {
                "id": org.id if org else None,
                "name": org.name if org else None,
                "slug": org.slug if org else None,
            }
            if org
            else None,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{org_id}/invitations")
async def list_invitations(
    org_id: int,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "read")),
):
    """
    List pending (non-expired, non-accepted) invitations for this organization.

    Returns invitations ordered newest-first.  Each entry includes:
    - ``id``, ``email``, ``role``, ``token``, ``expires_at`` (ISO-8601 UTC)
    - ``invited_by``: username of the inviter, or ``null`` if the inviter
      no longer exists.

    Expired and already-accepted invitations are excluded.  Use the ``token``
    to construct the shareable accept link:
    ``<frontend_base>/invitations/<token>/accept``

    **Requires:** Organization permission ``members:read``
    """
    from database.models.organization_models import OrgInvitation
    from database.models.user_models import User

    with get_db_session() as db:
        invitations = (
            db.query(OrgInvitation)
            .filter(
                OrgInvitation.organization_id == org_id,
                OrgInvitation.accepted_at == None,  # noqa: E711
                OrgInvitation.expires_at > datetime.utcnow(),
            )
            .order_by(OrgInvitation.id.desc())
            .all()
        )
        result = []
        for inv in invitations:
            inviter = db.query(User).filter(User.id == inv.invited_by).first() if inv.invited_by else None
            result.append(
                {
                    "id": inv.id,
                    "email": inv.email,
                    "role": inv.role,
                    "token": inv.token,
                    "expires_at": inv.expires_at.isoformat(),
                    "invited_by": inviter.user_name if inviter else None,
                }
            )
        return {"invitations": result}


@router.delete("/{org_id}/invitations/{invitation_id}")
async def cancel_invitation(
    org_id: int,
    invitation_id: int,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "invite")),
):
    """
    Cancel (revoke) a pending invitation by ID.

    Only invitations that belong to this organisation and have not yet been
    accepted can be cancelled.  The invitation row is hard-deleted from the
    database; the accept link becomes permanently invalid.

    **Requires:** Organization permission ``members:invite``

    **Errors (404):** invitation not found, already accepted, or belongs
    to a different organisation.
    """
    from database.models.organization_models import OrgInvitation

    with get_db_session() as db:
        invitation = (
            db.query(OrgInvitation)
            .filter(
                OrgInvitation.id == invitation_id,
                OrgInvitation.organization_id == org_id,
                OrgInvitation.accepted_at == None,  # noqa: E711
            )
            .first()
        )
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found or already accepted")
        db.delete(invitation)
        db.commit()
        return {"message": "Invitation cancelled"}


@router.patch("/{org_id}/members/{user_id}")
async def update_member(
    org_id: int,
    user_id: int,
    req: UpdateMemberRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "write")),
):
    """
    Update a member's role, groups, or settings.

    **Requires:** Organization permission `members:write`

    Supports:
    - role: Direct role assignment (owner, admin, manager, developer, viewer)
    - group_ids: List of group IDs to assign member to
    - use_groups: If true, permissions inherit from groups instead of direct role
    - password: Admin can reset member's password
    - auth_provider: Change authentication method (password, google, github, sso)
    """
    try:
        member = OrganizationService.get_member(org_id, user_id)
        if not member:
            raise HTTPException(status_code=404, detail="Member not found")

        # Update role if provided - enforce role hierarchy
        if req.role:
            ROLE_HIERARCHY = ["owner", "admin", "manager", "developer", "viewer", "guest"]
            acting_role = ctx.member.role if ctx.member else None
            acting_idx = ROLE_HIERARCHY.index(acting_role) if acting_role in ROLE_HIERARCHY else len(ROLE_HIERARCHY)
            target_idx = ROLE_HIERARCHY.index(req.role) if req.role in ROLE_HIERARCHY else -1
            if target_idx < 0:
                raise HTTPException(status_code=400, detail="Invalid role specified")
            if target_idx < acting_idx:
                raise HTTPException(status_code=403, detail="You don't have permission to assign this role")
            # Prevent privilege escalation via self-role-change
            if user_id == ctx.user_id:
                raise HTTPException(status_code=403, detail="You cannot change your own role")
            member = OrganizationService.update_member_role(org_id, user_id, req.role)

        # Update group assignments if provided
        if req.group_ids is not None:
            OrganizationService.update_member_groups(org_id, user_id, req.group_ids)

        # Update settings (use_groups flag)
        if req.use_groups is not None:
            settings = member.settings or {}
            settings["use_groups"] = req.use_groups
            OrganizationService.update_member_settings(org_id, user_id, settings)

        # Handle password reset (admin action) - only if auth_provider is password
        if req.password and not req.auth_provider:
            OrganizationService.reset_member_password(org_id, user_id, req.password)

        # Handle auth provider change (critical action)
        if req.auth_provider:
            OrganizationService.change_auth_provider(org_id, user_id, req.auth_provider, req.password)

        # Fetch updated member data
        updated_member = OrganizationService.get_member(org_id, user_id)
        group_ids = OrganizationService.get_member_group_ids(updated_member.id)
        use_groups = updated_member.settings.get("use_groups", False) if updated_member.settings else False

        return {
            "message": "Member updated",
            "member": {
                "id": updated_member.id,
                "user_id": updated_member.user_id,
                "email": updated_member.user.email if updated_member.user else None,
                "user_name": updated_member.user.user_name if updated_member.user else None,
                "role": updated_member.role,
                "is_active": updated_member.is_active,
                "joined_at": updated_member.joined_at.isoformat() if updated_member.joined_at else None,
                "group_ids": group_ids,
                "use_groups": use_groups,
                "auth_provider": updated_member.user.auth_provider if updated_member.user else None,
                "two_factor_enabled": getattr(updated_member.user, "two_factor_enabled", False)
                if updated_member.user
                else False,
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{org_id}/members/{user_id}")
async def remove_member(
    org_id: int, user_id: int, ctx: OrgMemberContext = Depends(require_org_permission("members", "delete"))
):
    """
    Remove a member from the organization.

    **Requires:** Organization permission `members:delete`
    """
    try:
        success = OrganizationService.remove_member(org_id, user_id)
        if not success:
            raise HTTPException(status_code=404, detail="Member not found")
        return {"message": "Member removed"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ========== Group Endpoints (DEPRECATED) ==========
# Groups functionality has been removed in favor of custom roles.
# These endpoints are kept for backward compatibility but return empty/deprecated responses.


@router.get("/{org_id}/groups")
async def list_groups(org_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    **DEPRECATED:** Groups functionality has been removed.
    Use custom roles instead for permission management.

    Returns empty list for backward compatibility.
    """
    return {
        "groups": [],
        "deprecated": True,
        "message": "Groups functionality has been removed. Use custom roles instead.",
    }


@router.post("/{org_id}/groups")
async def create_group(org_id: int, req: CreateGroupRequest, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    **DEPRECATED:** Groups functionality has been removed.
    Use custom roles instead for permission management.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.get("/{org_id}/groups/{group_id}")
async def get_group(org_id: int, group_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.patch("/{org_id}/groups/{group_id}")
async def update_group(
    org_id: int, group_id: int, req: UpdateGroupRequest, ctx: OrgMemberContext = Depends(require_org_member())
):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.delete("/{org_id}/groups/{group_id}")
async def delete_group(org_id: int, group_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.post("/{org_id}/groups/{group_id}/members")
async def add_group_member(
    org_id: int, group_id: int, req: AddGroupMemberRequest, ctx: OrgMemberContext = Depends(require_org_member())
):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


# ========== Role Endpoints ==========


@router.get("/{org_id}/roles")
async def list_roles(org_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    List organization roles.

    **Requires:** Organization membership
    """
    roles = OrganizationService.list_roles(org_id)
    return {
        "roles": [
            {
                "id": r.id,
                "name": r.name,
                "display_name": r.display_name,
                "description": r.description,
                "permissions": r.permissions,
                "priority": r.priority,
                "is_system": r.is_system,
            }
            for r in roles
        ]
    }


@router.post("/{org_id}/roles")
async def create_role(
    org_id: int, req: CreateRoleRequest, ctx: OrgMemberContext = Depends(require_org_permission("roles", "write"))
):
    """
    Create a custom role.

    **Requires:** Organization permission `roles:write`
    """
    try:
        sanitized_perms = _enforce_read_with_actions(req.permissions)
        role = OrganizationService.create_custom_role(
            org_id=org_id,
            name=req.name,
            display_name=req.display_name,
            description=req.description,
            permissions=sanitized_perms,
            priority=req.priority,
        )
        return {"message": "Role created", "role": {"id": role.id, "name": role.name}}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{org_id}/members/{member_id}/roles")
async def assign_role_to_member(
    org_id: int,
    member_id: int,
    req: AssignRoleRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("roles", "write")),
):
    """
    Assign a custom role to a member.

    **Requires:** Organization permission `roles:write`
    """
    try:
        assignment = OrganizationService.assign_custom_role_to_member(
            member_id=member_id,
            role_id=req.role_id,
            scope=req.scope,
            assigned_by=ctx.user_id,
        )
        return {"message": "Role assigned", "id": assignment.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{org_id}/groups/{group_id}/roles")
async def assign_role_to_group(
    org_id: int, group_id: int, req: AssignRoleRequest, ctx: OrgMemberContext = Depends(require_org_member())
):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.get("/{org_id}/roles/{role_id}")
async def get_role(org_id: int, role_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get a specific role.

    **Requires:** Organization membership
    """
    role = OrganizationService.get_role_by_id(role_id)
    if not role or role.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Role not found")

    return {
        "role": {
            "id": role.id,
            "name": role.name,
            "display_name": role.display_name,
            "description": role.description,
            "permissions": role.permissions,
            "priority": role.priority,
            "is_system": role.is_system,
        }
    }


@router.patch("/{org_id}/roles/{role_id}")
async def update_role(
    org_id: int,
    role_id: int,
    req: UpdateRoleRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("roles", "write")),
):
    """
    Update a custom role.

    **Requires:** Organization permission `roles:write`
    """
    try:
        existing = OrganizationService.get_role_by_id(role_id)
        if not existing or existing.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Role not found")
        kwargs = {}
        if req.name is not None:
            kwargs["name"] = req.name
        if req.display_name is not None:
            kwargs["display_name"] = req.display_name
        if req.description is not None:
            kwargs["description"] = req.description
        if req.priority is not None:
            kwargs["priority"] = req.priority
        if req.permissions is not None:
            kwargs["permissions"] = _enforce_read_with_actions(req.permissions)
        role = OrganizationService.update_role(role_id=role_id, **kwargs)
        if not role:
            raise HTTPException(status_code=404, detail="Role not found")
        return {"message": "Role updated", "role": {"id": role.id, "name": role.name}}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{org_id}/roles/{role_id}")
async def delete_role(
    org_id: int, role_id: int, ctx: OrgMemberContext = Depends(require_org_permission("roles", "delete"))
):
    """
    Delete a custom role.

    **Requires:** Organization permission `roles:delete`
    """
    try:
        success = OrganizationService.delete_role(role_id)
        if not success:
            raise HTTPException(status_code=404, detail="Role not found")
        return {"message": "Role deleted"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{org_id}/members/{member_id}/roles/{role_id}")
async def remove_role_from_member(
    org_id: int, member_id: int, role_id: int, ctx: OrgMemberContext = Depends(require_org_permission("roles", "write"))
):
    """
    Remove a custom role from a member.

    **Requires:** Organization permission `roles:write`
    """
    success = OrganizationService.remove_role_from_member(member_id, role_id)
    if not success:
        raise HTTPException(status_code=404, detail="Role assignment not found")
    return {"message": "Role removed from member"}


@router.delete("/{org_id}/groups/{group_id}/roles/{role_id}")
async def remove_role_from_group(
    org_id: int, group_id: int, role_id: int, ctx: OrgMemberContext = Depends(require_org_member())
):
    """
    **DEPRECATED:** Groups functionality has been removed.
    """
    raise HTTPException(status_code=410, detail="Groups functionality has been removed. Use custom roles instead.")


@router.get("/{org_id}/members/{user_id}/roles")
async def get_member_roles(org_id: int, user_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get all roles for a member (base and custom roles).

    **Requires:** Organization membership
    """
    roles = OrganizationService.get_member_roles(org_id, user_id)
    return roles


@router.get("/{org_id}/members/{user_id}/permissions")
async def get_member_permissions(org_id: int, user_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get all permissions for a member.

    **Requires:** Organization membership
    """
    permissions = OrganizationService.get_member_permissions(org_id, user_id)
    return {"permissions": permissions}


@router.post("/{org_id}/roles/sync-global/{role_name}")
async def sync_global_role(
    org_id: int, role_name: str, ctx: OrgMemberContext = Depends(require_org_permission("roles", "write"))
):
    """
    Sync a global platform role to the organization.

    **Requires:** Organization permission `roles:write`
    """
    role = OrganizationService.sync_global_role_to_org(org_id, role_name)
    if not role:
        raise HTTPException(status_code=404, detail=f"Global role '{role_name}' not found")
    return {"message": "Role synced", "role": {"id": role.id, "name": role.name}}


# ========== Settings Endpoints ==========


@router.get("/{org_id}/settings")
async def get_settings(org_id: int, ctx: OrgMemberContext = Depends(require_org_permission("settings", "read"))):
    """
    Get organization settings.

    **Requires:** Organization permission `settings:read`
    """
    org = OrganizationService.get_organization(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    return {"settings": org.settings}


@router.patch("/{org_id}/settings")
async def update_settings(
    org_id: int,
    req: UpdateSettingsRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("settings", "write")),
):
    """
    Update organization settings.

    **Requires:** Organization permission `settings:write`
    """
    org = OrganizationService.update_settings(org_id, req.settings)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    return {"message": "Settings updated", "settings": org.settings}


# ========== Environment Endpoints ==========

# Built-in environments every org starts with (value-only; labels provided
# here so the API is self-describing even without frontend context).
_DEFAULT_ENVIRONMENTS = [
    {"value": "development", "label": "Development"},
    {"value": "staging", "label": "Staging"},
    {"value": "production", "label": "Production"},
    {"value": "testing", "label": "Testing"},
]


class UpdateEnvironmentsRequest(BaseModel):
    """Replace the org's custom (non-default) environment list + optional display order
    and optional per-environment color overrides."""

    custom_environments: list
    # Full ordered list of env *values* (default + custom) reflecting the
    # user's preferred display order.  Omit to keep existing order.
    env_order: Optional[list] = None
    # Map of env value → palette colorIndex override.  Set to null to reset a
    # built-in env back to its default semantic color.
    env_color_overrides: Optional[dict] = None


def _build_env_list(settings: dict) -> list:
    """
    Merge defaults + custom environments, apply color overrides, and apply the
    stored display order.  Returns a fully ordered list ready for the API.
    """
    customs = (settings or {}).get("custom_environments", [])
    color_overrides = (settings or {}).get("env_color_overrides", {}) or {}
    all_envs = _DEFAULT_ENVIRONMENTS + customs

    # Apply per-env color index overrides
    result = []
    for env in all_envs:
        e = dict(env)
        if e["value"] in color_overrides:
            ci = color_overrides[e["value"]]
            if ci is None:
                e.pop("colorIndex", None)  # reset to default
            else:
                e["colorIndex"] = ci
        result.append(e)

    env_order = (settings or {}).get("env_order")
    if not env_order:
        return result

    # Sort by the stored order; anything not listed goes to the end.
    order_index = {v: i for i, v in enumerate(env_order)}
    return sorted(result, key=lambda e: order_index.get(e["value"], 9999))


@router.get("/{org_id}/environments")
async def list_environments(
    org_id: int,
    ctx: OrgMemberContext = Depends(require_org_member()),
):
    """
    Return the merged list of default + custom environments for the org,
    in the user-defined display order.

    **Requires:** Organization membership
    """
    org = OrganizationService.get_organization(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"environments": _build_env_list(org.settings)}


@router.patch("/{org_id}/environments")
async def update_environments(
    org_id: int,
    req: UpdateEnvironmentsRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("settings", "write")),
):
    """
    Replace the org's custom environments list and (optionally) the display order.

    Only custom environments (non-default) are stored; defaults are always
    injected at read time.  The display order covers both default and custom
    environments.

    **Requires:** Organization permission `settings:write`
    """
    patch: dict = {"custom_environments": req.custom_environments}
    if req.env_order is not None:
        patch["env_order"] = req.env_order
    if req.env_color_overrides is not None:
        patch["env_color_overrides"] = req.env_color_overrides
    org = OrganizationService.update_settings(org_id, patch)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"environments": _build_env_list(org.settings)}


@router.get("/{org_id}/settings/effective")
async def get_effective_settings(org_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get effective settings for the current user.

    **Requires:** Organization membership
    """
    settings = OrganizationService.get_effective_settings(org_id, ctx.user_id)
    return {"settings": settings}


# ========== SSO Endpoints ==========


@router.get("/{org_id}/sso")
async def get_sso_config(org_id: int, ctx: OrgMemberContext = Depends(require_org_permission("sso", "read"))):
    """
    Get SSO configuration.

    **Requires:** Organization permission `sso:read`
    """
    config = OrganizationService.get_sso_config(org_id)
    if not config:
        return {"sso": None, "enabled": False}

    # Return config data for admins to edit (mask sensitive fields)
    config_data = config.config or {}
    safe_config = {}

    if config.provider == "saml":
        safe_config = {
            "idp_entity_id": config_data.get("idp_entity_id", ""),
            "idp_sso_url": config_data.get("idp_sso_url", ""),
            "sp_entity_id": config_data.get("sp_entity_id", ""),
            # Don't return certificate - too sensitive
            "has_certificate": bool(config_data.get("idp_certificate")),
        }
    elif config.provider == "oidc":
        safe_config = {
            "authorization_endpoint": config_data.get("authorization_endpoint", ""),
            "token_endpoint": config_data.get("token_endpoint", ""),
            "userinfo_endpoint": config_data.get("userinfo_endpoint", ""),
            "client_id": config_data.get("client_id", ""),
            # Don't return client_secret
            "has_client_secret": bool(config_data.get("client_secret")),
        }

    return {
        "sso": {
            "enabled": config.enabled,
            "provider": config.provider,
            "config": safe_config,
            "domain_whitelist": config.domain_whitelist,
            "auto_provision": config.auto_provision,
            "default_role": config.default_role,
        },
        "enabled": config.enabled,
    }


@router.post("/{org_id}/sso")
async def configure_sso(
    org_id: int, req: SSOConfigRequest, ctx: OrgMemberContext = Depends(require_org_permission("sso", "write"))
):
    """
    Configure SSO for the organization.

    **Requires:** Organization permission `sso:write`
    """
    try:
        config = OrganizationService.configure_sso(
            org_id=org_id,
            provider=req.provider,
            config=req.config,
            domain_whitelist=req.domain_whitelist,
            auto_provision=req.auto_provision,
            default_role=req.default_role,
        )
        return {
            "message": "SSO configured",
            "sso": {
                "enabled": config.enabled,
                "provider": config.provider,
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{org_id}/sso/members-count")
async def get_sso_members_count(org_id: int, ctx: OrgMemberContext = Depends(require_org_permission("sso", "read"))):
    """
    Get the count of members using SSO authentication.

    **Requires:** Organization permission `sso:read`
    """
    count = OrganizationService.count_sso_members(org_id)
    return {"count": count}


@router.delete("/{org_id}/sso")
async def disable_sso(org_id: int, ctx: OrgMemberContext = Depends(require_org_permission("sso", "write"))):
    """
    Disable SSO for the organization.

    Will fail if members are using SSO authentication.

    **Requires:** Organization permission `sso:write`
    """
    try:
        OrganizationService.disable_sso(org_id)
        return {"message": "SSO disabled"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ========== Member Usage Limits ==========


class UpdateMemberUsageLimitsRequest(BaseModel):
    """Request to update member usage limits."""

    monthly_limit_usd: Optional[float] = None
    daily_limit_usd: Optional[float] = None
    caa_limit_usd: Optional[float] = None
    pea_limit_usd: Optional[float] = None
    taa_limit_usd: Optional[float] = None
    project_analysis_limit_usd: Optional[float] = None


@router.get("/{org_id}/members/{user_id}/usage-limits")
async def get_member_usage_limits(
    org_id: int, user_id: int, ctx: OrgMemberContext = Depends(require_org_permission("members", "read"))
):
    """
    Get usage limits for a specific member.

    **Requires:** Organization permission `members:read`
    """
    limits = OrganizationService.get_member_usage_limits(org_id, user_id)
    return {"user_id": user_id, "limits": limits}


@router.patch("/{org_id}/members/{user_id}/usage-limits")
async def update_member_usage_limits(
    org_id: int,
    user_id: int,
    req: UpdateMemberUsageLimitsRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "write")),
):
    """
    Update usage limits for a specific member.

    **Requires:** Organization permission `members:write`
    """
    try:
        limits = OrganizationService.update_member_usage_limits(
            org_id=org_id,
            user_id=user_id,
            monthly_limit_usd=req.monthly_limit_usd,
            daily_limit_usd=req.daily_limit_usd,
            caa_limit_usd=req.caa_limit_usd,
            pea_limit_usd=req.pea_limit_usd,
            taa_limit_usd=req.taa_limit_usd,
            project_analysis_limit_usd=req.project_analysis_limit_usd,
            set_by=ctx.user.get("id"),
        )
        return {"message": "Usage limits updated", "user_id": user_id, "limits": limits}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{org_id}/subscription")
async def get_org_subscription(org_id: int, ctx: OrgMemberContext = Depends(require_org_member())):
    """
    Get organization's subscription info.

    **Requires:** Organization membership
    """
    from services.platform_admin_service import PlatformAdminService

    sub = PlatformAdminService.get_org_subscription(org_id)
    return {"subscription": sub}


# ========== Repo ACL Endpoints (Plan §4.4 — Repo RBAC) ==========


@router.get(
    "/{org_id}/repositories",
    summary="List repositories registered to an organization.",
)
async def list_org_repositories(
    org_id: int,
    ctx: OrgMemberContext = Depends(require_org_permission("repositories", "read")),
):
    """Return repositories available for org-level repo ACL assignment."""
    with get_db_session() as db:
        repos = (
            db.query(OrgRepository)
            .filter(OrgRepository.organization_id == org_id)
            .order_by(OrgRepository.status.asc(), OrgRepository.full_name.asc())
            .all()
        )
    return {"repositories": [_repo_to_dict(repo) for repo in repos], "count": len(repos)}


class RepoAccessAssignRequest(BaseModel):
    repo_id: int
    permission_level: str = "read"


@router.get(
    "/{org_id}/members/{user_id}/repo-access",
    summary="List a member's repository allowlist (Repo RBAC).",
)
async def list_member_repo_access(
    org_id: int,
    user_id: int,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "read")),
):
    """Return the user's effective repo allowlist plus the mode flag.

    Requires the caller to have ``members:read`` so that org admins can
    audit who's allowed where without escalating to ``members:write``.
    """
    claims = OrganizationService.get_repo_access_claims(org_id=org_id, user_id=user_id)
    rows = OrganizationService.list_user_repos(org_id=org_id, user_id=user_id)
    return {
        "user_id": user_id,
        "org_id": org_id,
        "repo_access_mode": claims["repo_access_mode"],
        "repo_scopes": claims["repo_scopes"],
        "rows": rows,
    }


@router.post(
    "/{org_id}/members/{user_id}/repo-access",
    summary="Grant or update a member's repo ACL row (Repo RBAC).",
)
async def assign_member_repo_access(
    org_id: int,
    user_id: int,
    req: RepoAccessAssignRequest,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "write")),
):
    """Idempotent: re-assigning the same (user, repo) updates the level."""
    try:
        row = OrganizationService.assign_repo_access(
            org_id=org_id,
            user_id=user_id,
            repo_id=req.repo_id,
            permission_level=req.permission_level,
            granted_by=ctx.user.get("id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "message": "Repo access granted",
        "row": {
            "repo_id": row.repo_id,
            "permission_level": row.permission_level,
        },
    }


@router.delete(
    "/{org_id}/members/{user_id}/repo-access/{repo_id}",
    summary="Revoke a member's repo ACL row (Repo RBAC).",
)
async def revoke_member_repo_access(
    org_id: int,
    user_id: int,
    repo_id: int,
    ctx: OrgMemberContext = Depends(require_org_permission("members", "write")),
):
    removed = OrganizationService.revoke_repo_access(
        org_id=org_id,
        user_id=user_id,
        repo_id=repo_id,
        revoked_by=ctx.user.get("id"),
    )
    if not removed:
        raise HTTPException(status_code=404, detail="ACL row not found")
    return {"message": "Repo access revoked"}
