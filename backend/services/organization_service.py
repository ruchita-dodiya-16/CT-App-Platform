"""
Organization Service - Business logic for multi-tenant organization management.

Handles:
- Organization CRUD operations
- Member management (invite, add, remove, update roles)
- Group management
- Role management (custom roles)
- Settings management
- SSO configuration
"""

import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)

from sqlalchemy.orm import joinedload

from core.cache import permission_cache
from core.config import get_settings
from core.constants import DEFAULT_ORG_ROLES, TIER_LIMITS
from database.db import SessionLocal
from database.models import (
    Organization,
    OrgGroup,
    OrgGroupMember,
    OrgGroupRole,
    OrgInvitation,
    OrgMember,
    OrgMemberCustomRole,
    OrgRepository,
    OrgRole,
    OrgSSOConfig,
    User,
    UserRepoACL,
)
from database.models.subscription_models import OrgSubscription, SubscriptionPlan


class OrganizationService:
    """Service for organization management operations."""

    # ========== Organization CRUD ==========

    @staticmethod
    def create_organization(
        name: str,
        slug: str,
        owner_user_id: int,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        subscription_tier: str = "free",
        default_member_role: str = "developer",
        owner_org_role: str = "owner",
        custom_role_permissions: Optional[dict] = None,
    ) -> Organization:
        """Create a new organization with default roles and owner.

        Args:
            custom_role_permissions: Optional dict mapping role names to their
                permission overrides, e.g. {"admin": {"caa": ["read", "write"]}, ...}.
                When provided, these replace the DEFAULT_ORG_ROLES permissions for
                the matching roles.
            owner_org_role: The org-level role to assign to the owner (default: "owner").
        """
        with SessionLocal() as db:
            # Check slug uniqueness
            existing = db.query(Organization).filter(Organization.slug == slug).first()
            if existing:
                raise ValueError(f"Organization slug '{slug}' already exists")

            # Build initial feature flags. api_keys is disabled by default
            # unless FEATURE_API_KEYS=true is explicitly set in the environment.
            initial_features: dict = {}
            if not get_settings().FEATURE_API_KEYS:
                initial_features["api_keys"] = False

            # Create organization
            org = Organization(
                name=name,
                slug=slug,
                display_name=display_name or name,
                description=description,
                subscription_tier=subscription_tier,
                subscription_data=TIER_LIMITS.get(subscription_tier, {}),
                settings={
                    "allow_member_override": False,
                    "default_member_role": default_member_role,
                    "require_2fa": False,
                },
                features=initial_features,
            )
            db.add(org)
            db.flush()

            # Create default roles, applying custom permission overrides if provided
            for role_data in DEFAULT_ORG_ROLES:
                role_perms = role_data["permissions"]
                if custom_role_permissions and role_data["name"] in custom_role_permissions:
                    custom_perms = custom_role_permissions[role_data["name"]]
                    if isinstance(custom_perms, dict):
                        # Enforce read whenever any other action is present
                        for cat, actions in custom_perms.items():
                            if isinstance(actions, list) and len(actions) > 0:
                                has_non_read = any(a != "read" for a in actions)
                                if has_non_read and "read" not in actions:
                                    actions.append("read")
                        role_perms = custom_perms

                role = OrgRole(
                    organization_id=org.id,
                    name=role_data["name"],
                    display_name=role_data["display_name"],
                    description=role_data["description"],
                    permissions=role_perms,
                    priority=role_data["priority"],
                    is_system=role_data["is_system"],
                )
                db.add(role)

            # Add owner as first member with specified org role
            effective_owner_role = owner_org_role if owner_org_role else "owner"
            owner_member = OrgMember(
                organization_id=org.id,
                user_id=owner_user_id,
                role=effective_owner_role,
                is_active=True,
                can_override_settings=True,
            )
            db.add(owner_member)

            # Create default subscription for the organization
            free_plan = (
                db.query(SubscriptionPlan)
                .filter(SubscriptionPlan.plan_type == "free", SubscriptionPlan.is_active == True)
                .first()
            )
            if free_plan:
                org_sub = OrgSubscription(
                    organization_id=org.id,
                    plan_id=free_plan.id,
                    status="active",
                    billing_cycle="monthly",
                    current_period_start=datetime.utcnow(),
                    current_period_end=datetime.utcnow() + timedelta(days=30),
                )
                db.add(org_sub)

            db.commit()
            db.refresh(org)
            return org

    @staticmethod
    def get_organization(org_id: int) -> Optional[Organization]:
        """Get organization by ID."""
        with SessionLocal() as db:
            return db.query(Organization).filter(Organization.id == org_id).first()

    @staticmethod
    def get_organization_by_slug(slug: str) -> Optional[Organization]:
        """Get organization by slug."""
        with SessionLocal() as db:
            return db.query(Organization).filter(Organization.slug == slug).first()

    # Personal org auto-creation has been removed.
    # Project analysis and other features now scope by (organization_id=NULL, created_by=user_id)
    # when the user has no organization context.

    @staticmethod
    def list_organizations(
        user_id: Optional[int] = None,
        status: str = "active",
        limit: int = 50,
        offset: int = 0,
    ) -> List[Organization]:
        """List organizations, optionally filtered by user membership."""
        with SessionLocal() as db:
            query = db.query(Organization)

            if status:
                query = query.filter(Organization.status == status)

            if user_id:
                query = query.join(OrgMember).filter(OrgMember.user_id == user_id, OrgMember.is_active == True)

            return query.offset(offset).limit(limit).all()

    @staticmethod
    def update_organization(org_id: int, updates: Dict[str, Any]) -> Optional[Organization]:
        """Update organization details."""
        with SessionLocal() as db:
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                return None

            allowed_fields = ["name", "display_name", "description", "logo_url", "settings", "features"]
            for field, value in updates.items():
                if field in allowed_fields:
                    setattr(org, field, value)

            db.commit()
            db.refresh(org)
            return org

    @staticmethod
    def delete_organization(org_id: int) -> bool:
        """Delete an organization (soft delete by setting status)."""
        with SessionLocal() as db:
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                return False

            org.status = "archived"
            db.commit()
            return True

    # ========== Member Management ==========

    @staticmethod
    def add_member(
        org_id: int,
        user_id: int,
        role: str = "member",
        added_by: Optional[int] = None,
    ) -> OrgMember:
        """Add a user as a member of an organization."""
        with SessionLocal() as db:
            # Check if already a member
            existing = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if existing:
                if not existing.is_active:
                    existing.is_active = True
                    existing.role = role
                    db.commit()
                    db.refresh(existing)
                    return existing
                raise ValueError("User is already a member")

            # Check subscription-tier total-member limit
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if org:
                limits = org.subscription_data or TIER_LIMITS.get(org.subscription_tier, {})
                max_members = limits.get("max_members", -1)
                if max_members > 0:
                    current_count = (
                        db.query(OrgMember)
                        .filter(OrgMember.organization_id == org_id, OrgMember.is_active == True)
                        .count()
                    )
                    if current_count >= max_members:
                        raise ValueError(f"Member limit ({max_members}) reached")

            # Check per-role seat limit from org settings
            OrganizationService._check_seat_limit(org_id, role, db)

            member = OrgMember(
                organization_id=org_id,
                user_id=user_id,
                role=role,
                is_active=True,
            )
            db.add(member)
            db.commit()
            db.refresh(member)
            return member

    @staticmethod
    def remove_member(org_id: int, user_id: int) -> bool:
        """Remove a member from an organization."""
        with SessionLocal() as db:
            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if not member:
                return False

            # Cannot remove the owner
            if member.role == "owner":
                raise ValueError("Cannot remove the organization owner")

            member.is_active = False
            db.commit()
            return True

    @staticmethod
    def update_member_role(org_id: int, user_id: int, new_role: str) -> Optional[OrgMember]:
        """Update a member's base role."""
        with SessionLocal() as db:
            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if not member:
                return None

            # Cannot change owner role directly
            if member.role == "owner" and new_role != "owner":
                raise ValueError("Cannot demote owner. Transfer ownership first.")

            # Changing to a different role may consume a seat in the new role's
            # pool (e.g. promoting viewer→admin must respect max_admin_seats).
            if member.role != new_role:
                OrganizationService._check_seat_limit(org_id, new_role, db)

            member.role = new_role
            db.commit()
            db.refresh(member)
            OrganizationService._invalidate_org_permissions(org_id)
            return member

    @staticmethod
    def get_member(org_id: int, user_id: int) -> Optional[OrgMember]:
        """Get a specific member, eagerly loading the user relationship."""
        with SessionLocal() as db:
            return (
                db.query(OrgMember)
                .options(joinedload(OrgMember.user))
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )

    @staticmethod
    def get_user_memberships(user_id: int, include_inactive: bool = False) -> List[OrgMember]:
        """
        Get all organization memberships for a user.

        Args:
            user_id: User ID
            include_inactive: Include inactive memberships

        Returns:
            List of OrgMember objects
        """
        with SessionLocal() as db:
            query = db.query(OrgMember).filter(OrgMember.user_id == user_id)

            if not include_inactive:
                query = query.filter(OrgMember.is_active == True)

            return query.all()

    @staticmethod
    def list_members(
        org_id: int,
        role: Optional[str] = None,
        include_inactive: bool = False,
        include_demo_users: bool = False,
    ) -> List[OrgMember]:
        """
        List all members of an organization.

        Args:
            org_id: Organization ID
            role: Filter by role
            include_inactive: Include inactive members
            include_demo_users: Include demo users (default False to hide from org members)
        """
        with SessionLocal() as db:
            query = db.query(OrgMember).options(joinedload(OrgMember.user)).filter(OrgMember.organization_id == org_id)

            if not include_inactive:
                query = query.filter(OrgMember.is_active == True)

            if role:
                query = query.filter(OrgMember.role == role)

            members = query.all()

            # Filter out demo users unless explicitly requested
            if not include_demo_users:
                # Demo users have email pattern: demo@{slug}.ct-demo.local
                members = [m for m in members if not (m.user and m.user.email and ".ct-demo.local" in m.user.email)]

            return members

    # ========== Seat-limit helpers ==========

    @staticmethod
    def _check_seat_limit(org_id: int, role: str, db) -> None:
        """
        Raise ValueError if adding a member with *role* would exceed the
        per-role seat cap stored in org.settings (max_{role}_seats).
        Must be called inside an open DB session.
        """
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org or not org.settings:
            return
        seat_key = f"max_{role.lower()}_seats"
        max_seats = org.settings.get(seat_key)
        if max_seats is None or int(max_seats) <= 0:
            return
        current = (
            db.query(OrgMember)
            .filter(
                OrgMember.organization_id == org_id,
                OrgMember.role == role,
                OrgMember.is_active == True,  # noqa: E712
            )
            .count()
        )
        if current >= int(max_seats):
            raise ValueError(f"Seat limit reached: maximum {max_seats} {role} seat(s) allowed")

    # ========== Invitation Management ==========

    @staticmethod
    def create_invitation(
        org_id: int,
        email: str,
        role: str = "member",
        invited_by: Optional[int] = None,
        expires_days: int = 7,
        auth_provider: Optional[str] = None,
        password: Optional[str] = None,
        generate_password: bool = False,
        user_name: Optional[str] = None,
    ) -> Tuple[OrgInvitation, Optional[Dict[str, Any]]]:
        """
        Create an invitation to join an organization.

        If auth_provider and password/generate_password are provided, creates the user immediately
        and adds them as a member, returning the password if generated.

        Returns:
            Tuple of (invitation, user_info) where user_info contains password if generated
        """
        from passlib.context import CryptContext

        pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
        auth_provider = (auth_provider or "").strip() or None

        with SessionLocal() as db:
            # ── Seat-limit enforcement ──────────────────────────────────────
            OrganizationService._check_seat_limit(org_id, role, db)

            # ── Email-domain enforcement ────────────────────────────────────
            org_for_limits = db.query(Organization).filter(Organization.id == org_id).first()
            if org_for_limits and org_for_limits.settings:
                _allowed_domains = (org_for_limits.settings or {}).get("allowed_email_domains")
                if _allowed_domains:
                    _domains = [d.strip().lower() for d in str(_allowed_domains).split(",") if d.strip()]
                    if _domains:
                        _invitee_domain = email.split("@")[-1].lower() if "@" in email else ""
                        if _invitee_domain not in _domains:
                            raise ValueError(f"Email domain '{_invitee_domain}' is not allowed for this organization")

            # Check if user already exists
            user = db.query(User).filter(User.email == email).first()

            if user:
                # User exists - check if already an active member
                existing_member = (
                    db.query(OrgMember)
                    .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user.id)
                    .first()
                )

                if existing_member and existing_member.is_active:
                    raise ValueError("User is already an active member")

                # Update auth_provider on the user now so they can log in with the
                # provided credentials while the invitation is still pending.
                if auth_provider:
                    user.auth_provider = auth_provider

                # Generate or set password so the user can authenticate before accepting
                generated_password: Optional[str] = None
                if auth_provider == "password":
                    if generate_password and not password:
                        password = secrets.token_urlsafe(16)
                        generated_password = password
                    elif password:
                        generated_password = password
                    if password:
                        user.password_hash = pwd_context.hash(password)
                        user.must_change_password = True

                # Guard against duplicate pending invitations
                existing_invite = (
                    db.query(OrgInvitation)
                    .filter(
                        OrgInvitation.organization_id == org_id,
                        OrgInvitation.email == email,
                        OrgInvitation.accepted_at == None,  # noqa: E711
                        OrgInvitation.expires_at > datetime.utcnow(),
                    )
                    .first()
                )
                if existing_invite:
                    raise ValueError("Invitation already pending")

                # Create a pending invitation — member is added only when they accept
                invitation = OrgInvitation(
                    organization_id=org_id,
                    email=email,
                    role=role,
                    token=secrets.token_urlsafe(32),
                    invited_by=invited_by,
                    expires_at=datetime.utcnow() + timedelta(days=expires_days),
                    # accepted_at intentionally omitted — stays pending
                )
                db.add(invitation)
                db.commit()
                db.refresh(invitation)
                db.refresh(user)

                # Bust user cache so must_change_password is visible immediately
                if generated_password:
                    from core.cache import user_cache

                    user_cache.delete(f"user:{user.id}")

                user_info: Dict[str, Any] = {"user_id": user.id, "created": False}
                if generated_password:
                    user_info["password"] = generated_password
                return invitation, user_info

            # User doesn't exist - check if we should create them
            user_info = None
            if auth_provider:
                if auth_provider == "password":
                    # Generate password if requested
                    if generate_password and not password:
                        password = secrets.token_urlsafe(16)

                    if not password:
                        raise ValueError("Password required for password authentication")

                    if not user_name:
                        user_name = email.split("@")[0]

                    # Create user with password; mark must_change_password so the
                    # user is required to set their own password on first login.
                    user = User(
                        email=email,
                        user_name=user_name,
                        password_hash=pwd_context.hash(password),
                        auth_provider="password",
                        is_active=True,
                        is_verified=True,  # Pre-verified by admin
                        must_change_password=True,
                    )
                    db.add(user)
                    db.flush()

                    # Assign free trial subscription (as fallback if org doesn't have subscription)
                    try:
                        from database.models.subscription_models import SubscriptionPlan, UserSubscription

                        free_plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.plan_type == "free").first()
                        if free_plan:
                            user_sub = UserSubscription(
                                user_id=user.id,
                                plan_id=free_plan.id,
                                status="active",
                                billing_cycle="monthly",
                            )
                            db.add(user_sub)
                    except Exception:
                        pass  # Subscription tables may not exist yet

                    # Commit user + subscription; membership is granted when they accept
                    db.commit()
                    db.refresh(user)

                    user_info = {
                        "user_id": user.id,
                        "created": True,
                        "password": password,  # Return password for admin to share
                    }
                else:
                    # For OAuth/SSO, we still need invitation
                    # User will authenticate via their provider
                    pass

            # Check for existing pending invitation (only if not creating user)
            if not user_info:
                existing_invite = (
                    db.query(OrgInvitation)
                    .filter(
                        OrgInvitation.organization_id == org_id,
                        OrgInvitation.email == email,
                        OrgInvitation.accepted_at == None,
                        OrgInvitation.expires_at > datetime.utcnow(),
                    )
                    .first()
                )
                if existing_invite:
                    raise ValueError("Invitation already pending")

            # Create invitation (even if user was created, for audit trail)
            invitation = OrgInvitation(
                organization_id=org_id,
                email=email,
                role=role,
                token=secrets.token_urlsafe(32),
                invited_by=invited_by,
                expires_at=datetime.utcnow() + timedelta(days=expires_days),
            )
            db.add(invitation)
            db.commit()
            db.refresh(invitation)

            return invitation, user_info

    @staticmethod
    def get_invitation_by_token(token: str) -> Optional[OrgInvitation]:
        """Get invitation by token (for viewing before accepting)."""
        with SessionLocal() as db:
            return db.query(OrgInvitation).filter(OrgInvitation.token == token).first()

    @staticmethod
    def accept_invitation(token: str, user_id: int) -> OrgMember:
        """Accept an invitation and become a member."""
        with SessionLocal() as db:
            invitation = (
                db.query(OrgInvitation)
                .filter(
                    OrgInvitation.token == token,
                    OrgInvitation.accepted_at == None,
                    OrgInvitation.expires_at > datetime.utcnow(),
                )
                .first()
            )
            if not invitation:
                raise ValueError("Invalid or expired invitation")

            # Verify email matches
            user = db.query(User).filter(User.id == user_id).first()
            if not user or user.email != invitation.email:
                raise ValueError("Invitation email does not match")

            # Enforce seat limit BEFORE stamping accepted_at so that a failed
            # check never leaves a partially-accepted row in the DB.
            existing_member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.organization_id == invitation.organization_id,
                    OrgMember.user_id == user_id,
                )
                .first()
            )
            if not existing_member:
                OrganizationService._check_seat_limit(invitation.organization_id, invitation.role, db)

            # Mark invitation as accepted only after all validation passes
            invitation.accepted_at = datetime.utcnow()

            # Add as member, reactivating an existing inactive record if present
            existing_member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.organization_id == invitation.organization_id,
                    OrgMember.user_id == user_id,
                )
                .first()
            )
            if existing_member:
                existing_member.is_active = True
                existing_member.role = invitation.role
                member = existing_member
            else:
                member = OrgMember(
                    organization_id=invitation.organization_id,
                    user_id=user_id,
                    role=invitation.role,
                    is_active=True,
                )
                db.add(member)
            db.commit()
            db.refresh(member)
            return member

    # ========== Group Management ==========

    @staticmethod
    def create_group(
        org_id: int,
        name: str,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        group_type: str = "team",
        parent_id: Optional[int] = None,
        role_ids: Optional[List[int]] = None,
        custom_permissions: Optional[Dict[str, List[str]]] = None,
    ) -> OrgGroup:
        """Create a new group within an organization with optional roles and custom permissions."""
        with SessionLocal() as db:
            # Check tier limits
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if org:
                limits = org.subscription_data or {}
                max_groups = limits.get("max_groups", -1)
                if max_groups > 0:
                    current_count = db.query(OrgGroup).filter(OrgGroup.organization_id == org_id).count()
                    if current_count >= max_groups:
                        raise ValueError(f"Group limit ({max_groups}) reached")

            # Prepare settings with custom permissions
            settings = {}
            if custom_permissions:
                settings["custom_permissions"] = custom_permissions

            group = OrgGroup(
                organization_id=org_id,
                name=name,
                display_name=display_name or name,
                description=description,
                group_type=group_type,
                parent_id=parent_id,
                settings=settings if settings else None,
            )
            db.add(group)
            db.flush()  # Get the group ID

            # Assign roles to the group
            if role_ids:
                for role_id in role_ids:
                    # Verify role exists and belongs to this org
                    role = db.query(OrgRole).filter(OrgRole.id == role_id, OrgRole.organization_id == org_id).first()
                    if role:
                        assignment = OrgGroupRole(
                            group_id=group.id,
                            role_id=role_id,
                            scope={},
                        )
                        db.add(assignment)

            db.commit()
            db.refresh(group)
            return group

    @staticmethod
    def add_member_to_group(
        group_id: int,
        member_id: int,
        is_leader: bool = False,
    ) -> OrgGroupMember:
        """Add a member to a group."""
        with SessionLocal() as db:
            existing = (
                db.query(OrgGroupMember)
                .filter(OrgGroupMember.group_id == group_id, OrgGroupMember.member_id == member_id)
                .first()
            )
            if existing:
                raise ValueError("Member already in group")

            group_member = OrgGroupMember(
                group_id=group_id,
                member_id=member_id,
                is_leader=is_leader,
            )
            db.add(group_member)
            db.commit()
            db.refresh(group_member)
            return group_member

    @staticmethod
    def list_groups(org_id: int) -> List[OrgGroup]:
        """List all groups in an organization."""
        with SessionLocal() as db:
            return db.query(OrgGroup).filter(OrgGroup.organization_id == org_id).all()

    @staticmethod
    def get_group(org_id: int, group_id: int) -> Optional[OrgGroup]:
        """Get a specific group."""
        with SessionLocal() as db:
            return db.query(OrgGroup).filter(OrgGroup.organization_id == org_id, OrgGroup.id == group_id).first()

    @staticmethod
    def get_group_members(group_id: int) -> List[OrgGroupMember]:
        """Get all members in a group."""
        with SessionLocal() as db:
            return (
                db.query(OrgGroupMember)
                .options(joinedload(OrgGroupMember.member).joinedload(OrgMember.user))
                .filter(OrgGroupMember.group_id == group_id)
                .all()
            )

    @staticmethod
    def get_group_member_count(group_id: int) -> int:
        """Get the count of members in a group."""
        with SessionLocal() as db:
            return db.query(OrgGroupMember).filter(OrgGroupMember.group_id == group_id).count()

    @staticmethod
    def get_group_role_ids(group_id: int) -> List[int]:
        """Get all role IDs assigned to a group."""
        with SessionLocal() as db:
            assignments = db.query(OrgGroupRole).filter(OrgGroupRole.group_id == group_id).all()
            return [a.role_id for a in assignments]

    @staticmethod
    def get_member_group_ids(member_id: int) -> List[int]:
        """Get all group IDs a member belongs to."""
        with SessionLocal() as db:
            memberships = db.query(OrgGroupMember).filter(OrgGroupMember.member_id == member_id).all()
            return [m.group_id for m in memberships]

    @staticmethod
    def update_group(
        org_id: int,
        group_id: int,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        group_type: Optional[str] = None,
        role_ids: Optional[List[int]] = None,
        custom_permissions: Optional[Dict[str, List[str]]] = None,
    ) -> Optional[OrgGroup]:
        """Update a group's details, roles, and custom permissions."""
        with SessionLocal() as db:
            group = db.query(OrgGroup).filter(OrgGroup.organization_id == org_id, OrgGroup.id == group_id).first()
            if not group:
                return None

            # Update basic fields
            if display_name is not None:
                group.display_name = display_name
            if description is not None:
                group.description = description
            if group_type is not None:
                group.group_type = group_type

            # Update custom permissions in settings
            if custom_permissions is not None:
                settings = group.settings or {}
                settings["custom_permissions"] = custom_permissions
                group.settings = settings

            # Update role assignments
            if role_ids is not None:
                # Remove existing role assignments
                db.query(OrgGroupRole).filter(OrgGroupRole.group_id == group_id).delete()

                # Add new role assignments
                for role_id in role_ids:
                    # Verify role exists and belongs to this org
                    role = db.query(OrgRole).filter(OrgRole.id == role_id, OrgRole.organization_id == org_id).first()
                    if role:
                        assignment = OrgGroupRole(
                            group_id=group_id,
                            role_id=role_id,
                            scope={},
                        )
                        db.add(assignment)

            db.commit()
            db.refresh(group)
            return group

    @staticmethod
    def delete_group(org_id: int, group_id: int) -> bool:
        """Delete a group."""
        with SessionLocal() as db:
            group = db.query(OrgGroup).filter(OrgGroup.organization_id == org_id, OrgGroup.id == group_id).first()
            if not group:
                return False

            # Delete group member associations
            db.query(OrgGroupMember).filter(OrgGroupMember.group_id == group_id).delete()

            # Delete group role associations
            db.query(OrgGroupRole).filter(OrgGroupRole.group_id == group_id).delete()

            # Delete the group
            db.delete(group)
            db.commit()
            return True

    @staticmethod
    def update_member_groups(org_id: int, user_id: int, group_ids: List[int]) -> bool:
        """Update a member's group assignments."""
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return False

            # Remove existing group memberships
            db.query(OrgGroupMember).filter(OrgGroupMember.member_id == member.id).delete()

            # Add new group memberships
            for group_id in group_ids:
                # Verify group exists and belongs to this org
                group = db.query(OrgGroup).filter(OrgGroup.id == group_id, OrgGroup.organization_id == org_id).first()
                if group:
                    membership = OrgGroupMember(
                        group_id=group_id,
                        member_id=member.id,
                        is_leader=False,
                    )
                    db.add(membership)

            db.commit()
            return True

    @staticmethod
    def update_member_settings(org_id: int, user_id: int, settings: Dict[str, Any]) -> Optional[OrgMember]:
        """Update a member's settings."""
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return None

            current_settings = member.settings or {}
            current_settings.update(settings)
            member.settings = current_settings
            db.commit()
            db.refresh(member)
            return member

    @staticmethod
    def reset_member_password(org_id: int, user_id: int, new_password: str) -> bool:
        """Reset a member's password (admin action)."""
        from utils.security import hash_password

        with SessionLocal() as db:
            # Verify membership
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return False

            # Update user's password
            user = db.query(User).filter(User.id == user_id).first()
            if not user:
                return False

            user.password_hash = hash_password(new_password)
            user.must_change_password = True  # Force the member to choose their own password
            db.commit()

            # Bust the user cache so must_change_password=True is visible
            # immediately on the next /me call (OAuth or otherwise).
            from core.cache import user_cache

            user_cache.delete(f"user:{user_id}")
            return True

    @staticmethod
    def change_auth_provider(org_id: int, user_id: int, new_provider: str, password: Optional[str] = None) -> bool:
        """
        Change a member's authentication provider.

        When changing to 'password', a password must be provided.
        When changing from 'password' to OAuth, the password_hash is cleared.
        """
        from utils.security import hash_password

        valid_providers = ["password", "google", "github", "sso"]
        if new_provider not in valid_providers:
            raise ValueError(f"Invalid auth provider. Must be one of: {', '.join(valid_providers)}")

        if new_provider == "password" and not password:
            raise ValueError("Password is required when switching to password authentication")

        with SessionLocal() as db:
            # Verify membership
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return False

            # Update user's auth provider
            user = db.query(User).filter(User.id == user_id).first()
            if not user:
                return False

            user.auth_provider = new_provider

            if new_provider == "password":
                user.password_hash = hash_password(password)
            else:
                # Clear password hash when switching to OAuth
                user.password_hash = None

            db.commit()

            # Invalidate user cache so the next /me call reflects the new
            # auth_provider immediately instead of serving stale data.
            from core.cache import user_cache

            user_cache.delete(f"user:{user_id}")
            return True

    # ========== Custom Role Management ==========

    @staticmethod
    def create_custom_role(
        org_id: int,
        name: str,
        permissions: Dict[str, List[str]],
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        priority: int = 0,
    ) -> OrgRole:
        """Create a custom role for an organization."""
        with SessionLocal() as db:
            # Check tier limits
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if org:
                limits = org.subscription_data or {}
                max_roles = limits.get("max_custom_roles", -1)
                if max_roles == 0:
                    raise ValueError("Custom roles not available in this tier")
                if max_roles > 0:
                    current_count = (
                        db.query(OrgRole).filter(OrgRole.organization_id == org_id, OrgRole.is_system == False).count()
                    )
                    if current_count >= max_roles:
                        raise ValueError(f"Custom role limit ({max_roles}) reached")

            role = OrgRole(
                organization_id=org_id,
                name=name,
                display_name=display_name or name,
                description=description,
                permissions=permissions,
                priority=priority,
                is_system=False,
            )
            db.add(role)
            db.commit()
            db.refresh(role)
            OrganizationService._invalidate_org_permissions(org_id)
            return role

    @staticmethod
    def assign_custom_role_to_member(
        member_id: int,
        role_id: int,
        scope: Optional[Dict] = None,
        assigned_by: Optional[int] = None,
    ) -> OrgMemberCustomRole:
        """Assign a custom role to a member."""
        with SessionLocal() as db:
            existing = (
                db.query(OrgMemberCustomRole)
                .filter(OrgMemberCustomRole.member_id == member_id, OrgMemberCustomRole.role_id == role_id)
                .first()
            )
            if existing:
                raise ValueError("Role already assigned to member")

            assignment = OrgMemberCustomRole(
                member_id=member_id,
                role_id=role_id,
                scope=scope or {},
                assigned_by=assigned_by,
            )
            db.add(assignment)
            db.commit()
            db.refresh(assignment)
            permission_cache.invalidate("perms:")
            return assignment

    @staticmethod
    def assign_role_to_group(
        group_id: int,
        role_id: int,
        scope: Optional[Dict] = None,
    ) -> OrgGroupRole:
        """Assign a role to a group (all members inherit it)."""
        with SessionLocal() as db:
            existing = (
                db.query(OrgGroupRole)
                .filter(OrgGroupRole.group_id == group_id, OrgGroupRole.role_id == role_id)
                .first()
            )
            if existing:
                raise ValueError("Role already assigned to group")

            assignment = OrgGroupRole(
                group_id=group_id,
                role_id=role_id,
                scope=scope or {},
            )
            db.add(assignment)
            db.commit()
            db.refresh(assignment)
            return assignment

    @staticmethod
    def list_roles(org_id: int) -> List[OrgRole]:
        """List all roles for an organization."""
        with SessionLocal() as db:
            return db.query(OrgRole).filter(OrgRole.organization_id == org_id).order_by(OrgRole.priority.desc()).all()

    @staticmethod
    def get_role_by_id(role_id: int) -> Optional[OrgRole]:
        """Get a role by ID."""
        with SessionLocal() as db:
            return db.query(OrgRole).filter(OrgRole.id == role_id).first()

    @staticmethod
    def get_role_permissions(org_id: int, role_name: str) -> Optional[Dict[str, List[str]]]:
        """Get permissions for an organization role by name.

        OrgRole.permissions are already physically updated when features
        change, so the primary path returns them as-is.  The fallback to
        DEFAULT_ORG_ROLES applies feature filtering since those defaults
        haven't been synced.
        """
        with SessionLocal() as db:
            role = db.query(OrgRole).filter(OrgRole.organization_id == org_id, OrgRole.name == role_name).first()
            if role:
                return role.permissions

            # Fallback to default role permissions from constants.
            # Must apply feature filtering since these are static defaults.
            from core.constants import DEFAULT_ORG_ROLES, filter_permissions_by_features

            for default_role in DEFAULT_ORG_ROLES:
                if default_role["name"] == role_name:
                    perms = default_role.get("permissions", {})
                    org = db.query(Organization).filter(Organization.id == org_id).first()
                    if org:
                        org_features = getattr(org, "features", None) or {}
                        perms = filter_permissions_by_features(perms, org_features)
                    return perms

            return None

    @staticmethod
    def update_role(
        role_id: int,
        name: Optional[str] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        permissions: Optional[Dict[str, List[str]]] = None,
        priority: Optional[int] = None,
    ) -> Optional[OrgRole]:
        """Update a custom role (cannot update system roles)."""
        with SessionLocal() as db:
            role = db.query(OrgRole).filter(OrgRole.id == role_id).first()
            if not role:
                return None
            if role.is_system:
                raise ValueError("Cannot modify system roles")

            if name is not None:
                role.name = name
            if display_name is not None:
                role.display_name = display_name
            if description is not None:
                role.description = description
            if permissions is not None:
                role.permissions = permissions
            if priority is not None:
                role.priority = priority

            db.commit()
            db.refresh(role)
            OrganizationService._invalidate_org_permissions(role.organization_id)
            return role

    @staticmethod
    def delete_role(role_id: int) -> bool:
        """Delete a custom role (cannot delete system roles)."""
        with SessionLocal() as db:
            role = db.query(OrgRole).filter(OrgRole.id == role_id).first()
            if not role:
                return False
            if role.is_system:
                raise ValueError("Cannot delete system roles")

            org_id = role.organization_id
            db.delete(role)
            db.commit()
            OrganizationService._invalidate_org_permissions(org_id)
            return True

    @staticmethod
    def remove_role_from_member(member_id: int, role_id: int) -> bool:
        """Remove a custom role from a member."""
        with SessionLocal() as db:
            assignment = (
                db.query(OrgMemberCustomRole)
                .filter(OrgMemberCustomRole.member_id == member_id, OrgMemberCustomRole.role_id == role_id)
                .first()
            )
            if not assignment:
                return False
            db.delete(assignment)
            db.commit()
            permission_cache.invalidate("perms:")
            return True

    @staticmethod
    def remove_role_from_group(group_id: int, role_id: int) -> bool:
        """Remove a role from a group."""
        with SessionLocal() as db:
            assignment = (
                db.query(OrgGroupRole)
                .filter(OrgGroupRole.group_id == group_id, OrgGroupRole.role_id == role_id)
                .first()
            )
            if not assignment:
                return False
            db.delete(assignment)
            db.commit()
            permission_cache.invalidate("perms:")
            return True

    @staticmethod
    def get_member_roles(org_id: int, user_id: int) -> Dict[str, Any]:
        """
        Get all roles for a member including base role, custom roles,
        and group-inherited roles.
        """
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return {"base_role": None, "custom_roles": [], "group_roles": []}

            result = {
                "base_role": member.role,
                "custom_roles": [],
                "group_roles": [],
            }

            # Get custom roles
            custom_assignments = db.query(OrgMemberCustomRole).filter(OrgMemberCustomRole.member_id == member.id).all()
            for ca in custom_assignments:
                role = db.query(OrgRole).filter(OrgRole.id == ca.role_id).first()
                if role:
                    result["custom_roles"].append(
                        {
                            "id": role.id,
                            "name": role.name,
                            "display_name": role.display_name,
                            "scope": ca.scope,
                        }
                    )

            # Get group-inherited roles
            group_memberships = db.query(OrgGroupMember).filter(OrgGroupMember.member_id == member.id).all()
            for gm in group_memberships:
                group = db.query(OrgGroup).filter(OrgGroup.id == gm.group_id).first()
                group_roles = db.query(OrgGroupRole).filter(OrgGroupRole.group_id == gm.group_id).all()
                for gr in group_roles:
                    role = db.query(OrgRole).filter(OrgRole.id == gr.role_id).first()
                    if role:
                        result["group_roles"].append(
                            {
                                "id": role.id,
                                "name": role.name,
                                "display_name": role.display_name,
                                "group_id": gm.group_id,
                                "group_name": group.name if group else None,
                                "scope": gr.scope,
                            }
                        )

            return result

    @staticmethod
    def get_user_global_roles(user_id: int) -> List[str]:
        """Platform-level roles removed; org RBAC only."""
        return []

    @staticmethod
    def sync_global_role_to_org(org_id: int, global_role_name: str) -> Optional[OrgRole]:
        """Platform roles removed; no sync from global Role table."""
        return None

    @staticmethod
    def sync_system_roles_for_org(org_id: int) -> dict:
        """Sync all DEFAULT_ORG_ROLES into a single org's org_roles table.

        - Updates permissions on existing system roles to match DEFAULT_ORG_ROLES.
        - Creates missing system roles (e.g. 'guest' added after org creation).
        - Never modifies custom (non-system) roles.

        Returns a dict with counts: {"updated": N, "created": N}.
        """
        counts = {"updated": 0, "created": 0}
        with SessionLocal() as db:
            for role_data in DEFAULT_ORG_ROLES:
                existing = (
                    db.query(OrgRole)
                    .filter(OrgRole.organization_id == org_id, OrgRole.name == role_data["name"])
                    .first()
                )
                if existing:
                    existing.permissions = role_data["permissions"]
                    existing.display_name = role_data["display_name"]
                    existing.description = role_data["description"]
                    existing.priority = role_data["priority"]
                    existing.is_system = True
                    counts["updated"] += 1
                else:
                    new_role = OrgRole(
                        organization_id=org_id,
                        name=role_data["name"],
                        display_name=role_data["display_name"],
                        description=role_data["description"],
                        permissions=role_data["permissions"],
                        priority=role_data["priority"],
                        is_system=True,
                    )
                    db.add(new_role)
                    counts["created"] += 1
            db.commit()
        OrganizationService._invalidate_org_permissions(org_id)
        return counts

    @staticmethod
    def sync_all_system_roles() -> dict:
        """Sync DEFAULT_ORG_ROLES across ALL organizations.

        Called at app startup and via management endpoints to ensure every org
        has up-to-date system roles.  Custom roles are never touched.

        Returns total counts: {"orgs": N, "updated": N, "created": N}.
        """
        totals = {"orgs": 0, "updated": 0, "created": 0}
        with SessionLocal() as db:
            org_ids = [row[0] for row in db.query(Organization.id).all()]
        for org_id in org_ids:
            counts = OrganizationService.sync_system_roles_for_org(org_id)
            totals["orgs"] += 1
            totals["updated"] += counts["updated"]
            totals["created"] += counts["created"]
        return totals

    # ========== Permission Checking ==========

    @staticmethod
    def _invalidate_org_permissions(org_id: int) -> None:
        """Invalidate all cached permissions for an organization."""
        permission_cache.invalidate(f"perms:{org_id}:")

    @staticmethod
    def get_member_permissions(org_id: int, user_id: int) -> Dict[str, List[str]]:
        """
        Get all permissions for a member including:
        - Base role permissions
        - Custom role permissions
        - Group-inherited permissions

        Results are cached for 60s with key ``perms:{org_id}:{user_id}``.
        Mutations that affect permissions call ``_invalidate_org_permissions``.
        """
        cache_key = f"perms:{org_id}:{user_id}"
        cached = permission_cache.get(cache_key)
        if cached is not None:
            return cached

        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id, OrgMember.is_active == True)
                .first()
            )
            if not member:
                return {}

            permissions: Dict[str, set] = {}

            # Get base role permissions
            base_role = db.query(OrgRole).filter(OrgRole.organization_id == org_id, OrgRole.name == member.role).first()
            if base_role and base_role.permissions:
                for resource, actions in base_role.permissions.items():
                    if resource not in permissions:
                        permissions[resource] = set()
                    permissions[resource].update(actions)

            # Get custom role permissions
            custom_roles = db.query(OrgMemberCustomRole).filter(OrgMemberCustomRole.member_id == member.id).all()
            for cr in custom_roles:
                role = db.query(OrgRole).filter(OrgRole.id == cr.role_id).first()
                if role and role.permissions:
                    for resource, actions in role.permissions.items():
                        if resource not in permissions:
                            permissions[resource] = set()
                        permissions[resource].update(actions)

            # Get group-inherited permissions
            group_memberships = db.query(OrgGroupMember).filter(OrgGroupMember.member_id == member.id).all()
            for gm in group_memberships:
                group_roles = db.query(OrgGroupRole).filter(OrgGroupRole.group_id == gm.group_id).all()
                for gr in group_roles:
                    role = db.query(OrgRole).filter(OrgRole.id == gr.role_id).first()
                    if role and role.permissions:
                        for resource, actions in role.permissions.items():
                            if resource not in permissions:
                                permissions[resource] = set()
                            permissions[resource].update(actions)

            result = {k: list(v) for k, v in permissions.items()}
            permission_cache.set(cache_key, result)
            return result

    @staticmethod
    def check_permission(org_id: int, user_id: int, resource: str, action: str) -> bool:
        """Check if a user has a specific permission in an organization.

        Disabled-feature resources are already stripped from OrgRole.permissions
        at toggle time, so no runtime feature check is needed here.
        """
        permissions = OrganizationService.get_member_permissions(org_id, user_id)

        # Check specific resource
        if resource in permissions:
            if "*" in permissions[resource] or action in permissions[resource]:
                return True

        return False

    # ========== SSO Configuration ==========

    @staticmethod
    def configure_sso(
        org_id: int,
        provider: str,
        config: Dict[str, Any],
        domain_whitelist: Optional[List[str]] = None,
        auto_provision: bool = True,
        default_role: str = "member",
    ) -> OrgSSOConfig:
        """Configure SSO for an organization."""
        with SessionLocal() as db:
            # Check if SSO is enabled for this tier
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if org:
                limits = org.subscription_data or {}
                if not limits.get("sso_enabled", False):
                    raise ValueError("SSO not available in this tier")

            # Check for existing config
            existing = db.query(OrgSSOConfig).filter(OrgSSOConfig.organization_id == org_id).first()

            if existing:
                existing.provider = provider
                existing.config = config
                existing.domain_whitelist = domain_whitelist or []
                existing.auto_provision = auto_provision
                existing.default_role = default_role
                existing.enabled = True
                db.commit()
                db.refresh(existing)
                return existing

            sso_config = OrgSSOConfig(
                organization_id=org_id,
                provider=provider,
                config=config,
                domain_whitelist=domain_whitelist or [],
                auto_provision=auto_provision,
                default_role=default_role,
                enabled=True,
            )
            db.add(sso_config)
            db.commit()
            db.refresh(sso_config)
            return sso_config

    @staticmethod
    def get_sso_config(org_id: int) -> Optional[OrgSSOConfig]:
        """Get SSO configuration for an organization."""
        with SessionLocal() as db:
            return db.query(OrgSSOConfig).filter(OrgSSOConfig.organization_id == org_id).first()

    @staticmethod
    def count_sso_members(org_id: int) -> int:
        """Count members using SSO authentication in an organization."""
        with SessionLocal() as db:
            count = (
                db.query(OrgMember)
                .join(User)
                .filter(OrgMember.organization_id == org_id, OrgMember.is_active == True, User.auth_provider == "sso")
                .count()
            )
            return count

    @staticmethod
    def disable_sso(org_id: int, force: bool = False) -> bool:
        """
        Disable SSO for an organization.

        Args:
            org_id: Organization ID
            force: If True, disable even if members are using SSO (not recommended)

        Raises:
            ValueError: If members are using SSO and force is False
        """
        # Check if any members are using SSO
        sso_member_count = OrganizationService.count_sso_members(org_id)
        if sso_member_count > 0 and not force:
            raise ValueError(
                f"Cannot disable SSO: {sso_member_count} member(s) are currently using SSO authentication. "
                f"Please change their authentication method first, or migrate them to another auth provider."
            )

        with SessionLocal() as db:
            config = db.query(OrgSSOConfig).filter(OrgSSOConfig.organization_id == org_id).first()
            if config:
                config.enabled = False
                db.commit()
                return True
            return False

    # ========== Settings Management ==========

    @staticmethod
    def update_settings(org_id: int, settings: Dict[str, Any]) -> Optional[Organization]:
        """Merge *settings* into the organisation's existing JSON settings blob.

        **Merge semantics:**
        - Keys present in *settings* with a non-``None`` value are set / updated.
        - Keys present in *settings* with value ``None`` are **removed** from the
          stored blob (treat ``None`` as "clear this setting").
        - Keys absent from *settings* are left untouched.

        **SQLAlchemy note:** a brand-new ``dict`` is always assigned to
        ``org.settings`` (never an in-place mutation of the existing object)
        so the JSON column is always detected as dirty and the ``UPDATE`` is
        unconditionally written to the database on ``commit()``.

        Returns the refreshed ``Organization`` instance, or ``None`` if the
        organisation does not exist.
        """
        with SessionLocal() as db:
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                return None

            # Build a NEW dict so SQLAlchemy detects the JSON column as dirty.
            # Mutating the existing dict in-place and re-assigning the same
            # reference is a no-op from SQLAlchemy's perspective and the commit
            # would not persist the change.
            # Keys sent as None are removed (treated as "clear this setting").
            merged = dict(org.settings or {})
            for key, value in settings.items():
                if value is None:
                    merged.pop(key, None)
                else:
                    merged[key] = value
            org.settings = merged
            db.commit()
            db.refresh(org)
            return org

    @staticmethod
    def get_effective_settings(org_id: int, user_id: int) -> Dict[str, Any]:
        """
        Get effective settings for a user in an organization.
        Merges org defaults with member overrides (if allowed).
        """
        with SessionLocal() as db:
            org = db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                return {}

            org_settings = org.settings or {}

            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if not member:
                return org_settings

            # If member can override and has settings, merge them
            if member.can_override_settings and member.settings:
                allow_override = org_settings.get("allow_member_override", False)
                if allow_override:
                    merged = org_settings.copy()
                    merged.update(member.settings)
                    return merged

            return org_settings

    @staticmethod
    def get_member_usage_limits(org_id: int, user_id: int) -> Optional[Dict]:
        """Get usage limits for a specific member."""
        from database.models.subscription_models import OrgMemberUsageLimit, OrgSubscription

        with SessionLocal() as db:
            org_sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
            if not org_sub:
                return None
            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if not member:
                return None
            limits = (
                db.query(OrgMemberUsageLimit)
                .filter(
                    OrgMemberUsageLimit.org_subscription_id == org_sub.id, OrgMemberUsageLimit.member_id == member.id
                )
                .first()
            )
            if limits:
                return {
                    "monthly_limit_usd": limits.monthly_limit_usd,
                    "daily_limit_usd": limits.daily_limit_usd,
                    "caa_limit_usd": limits.caa_limit_usd,
                    "pea_limit_usd": limits.pea_limit_usd,
                    "taa_limit_usd": limits.taa_limit_usd,
                    "project_analysis_limit_usd": limits.project_analysis_limit_usd,
                }
            return None

    @staticmethod
    def update_member_usage_limits(
        org_id: int,
        user_id: int,
        monthly_limit_usd: Optional[float] = None,
        daily_limit_usd: Optional[float] = None,
        caa_limit_usd: Optional[float] = None,
        pea_limit_usd: Optional[float] = None,
        taa_limit_usd: Optional[float] = None,
        project_analysis_limit_usd: Optional[float] = None,
        set_by: Optional[int] = None,
    ) -> Dict:
        """Update usage limits for a specific member."""
        from database.models.subscription_models import OrgMemberUsageLimit, OrgSubscription

        with SessionLocal() as db:
            org_sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
            if not org_sub:
                raise ValueError("Organization has no subscription")
            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id).first()
            )
            if not member:
                raise ValueError("Member not found")
            limits = (
                db.query(OrgMemberUsageLimit)
                .filter(
                    OrgMemberUsageLimit.org_subscription_id == org_sub.id, OrgMemberUsageLimit.member_id == member.id
                )
                .first()
            )
            if not limits:
                limits = OrgMemberUsageLimit(
                    org_subscription_id=org_sub.id,
                    member_id=member.id,
                    set_by=set_by,
                )
                db.add(limits)
            if monthly_limit_usd is not None:
                limits.monthly_limit_usd = monthly_limit_usd
            if daily_limit_usd is not None:
                limits.daily_limit_usd = daily_limit_usd
            if caa_limit_usd is not None:
                limits.caa_limit_usd = caa_limit_usd
            if pea_limit_usd is not None:
                limits.pea_limit_usd = pea_limit_usd
            if taa_limit_usd is not None:
                limits.taa_limit_usd = taa_limit_usd
            if project_analysis_limit_usd is not None:
                limits.project_analysis_limit_usd = project_analysis_limit_usd
            db.commit()
            return {
                "monthly_limit_usd": limits.monthly_limit_usd,
                "daily_limit_usd": limits.daily_limit_usd,
                "caa_limit_usd": limits.caa_limit_usd,
                "pea_limit_usd": limits.pea_limit_usd,
                "taa_limit_usd": limits.taa_limit_usd,
                "project_analysis_limit_usd": limits.project_analysis_limit_usd,
            }

    # ========== Repo RBAC (Phase H / §4.4) ==========
    #
    # The four methods below back the ``repo_scopes`` JWT claim and the
    # ``require_repo_access`` Platform middleware. Semantics:
    #
    # * Owners / admins / managers default to ``repo_access_mode="all"`` at
    #   JWT mint time and skip the ACL check entirely. Their ``repo_scopes``
    #   list is informational only.
    # * Members and viewers fall back to the per-row ACL. If they have ZERO
    #   rows, ``repo_access_mode`` stays ``"all"`` for backwards
    #   compatibility — orgs that never created an ACL row keep working as
    #   before.
    # * Custom roles can additionally narrow access via
    #   ``OrgMemberCustomRole.scope.repo_ids`` (intersection with the
    #   per-row ACL).

    # System org roles whose holders get repo_access_mode="all" implicitly.
    _REPO_RBAC_ALL_ACCESS_ROLES = {"owner", "admin", "manager"}

    @staticmethod
    def _has_implicit_all_access(role: str | None) -> bool:
        return (role or "").strip().lower() in OrganizationService._REPO_RBAC_ALL_ACCESS_ROLES

    @staticmethod
    def assign_repo_access(
        *,
        org_id: int,
        user_id: int,
        repo_id: int,
        permission_level: str = "read",
        granted_by: int | None = None,
    ) -> UserRepoACL:
        """Grant or upsert one user's access on one repo.

        Idempotent: re-assigning the same (org, user, repo) updates the
        permission level and clears any prior ``revoked_at``.

        Side effects:
        * Permission cache invalidated so the next ``/v1/auth/me`` reflects
          the updated ``repo_scopes`` immediately.
        * ``AccessGrantAtom`` fork-emit to Brain (best-effort, behind
          ``flags.governance``).
        """
        permission_level = (permission_level or "read").lower()
        if permission_level not in {"read", "write", "admin"}:
            raise ValueError(
                f"invalid permission_level: {permission_level} (expected read|write|admin)"
            )
        with SessionLocal() as db:
            repo = (
                db.query(OrgRepository)
                .filter(OrgRepository.id == repo_id)
                .first()
            )
            if not repo:
                raise ValueError(f"repository {repo_id} not found")
            # Allow personal-org repos (organization_id NULL) only when the
            # caller's org_id matches a sentinel value; otherwise enforce
            # tenant isolation.
            if repo.organization_id is not None and repo.organization_id != org_id:
                raise ValueError(
                    f"repository {repo_id} does not belong to org {org_id}"
                )
            member = (
                db.query(OrgMember)
                .filter(OrgMember.organization_id == org_id, OrgMember.user_id == user_id)
                .first()
            )
            if not member:
                raise ValueError(
                    f"user {user_id} is not a member of org {org_id}"
                )
            row = (
                db.query(UserRepoACL)
                .filter(
                    UserRepoACL.org_id == org_id,
                    UserRepoACL.user_id == user_id,
                    UserRepoACL.repo_id == repo_id,
                )
                .first()
            )
            if row:
                row.permission_level = permission_level
                row.granted_by = granted_by
                row.revoked_at = None
            else:
                row = UserRepoACL(
                    org_id=org_id,
                    user_id=user_id,
                    repo_id=repo_id,
                    permission_level=permission_level,
                    granted_by=granted_by,
                )
                db.add(row)
            db.commit()
            db.refresh(row)
            repo_full_name = repo.full_name
        OrganizationService._invalidate_org_permissions(org_id)
        OrganizationService._emit_access_grant_atom_safe(
            org_id=org_id,
            user_id=user_id,
            repo_full_name=repo_full_name,
            permission_level=permission_level,
            granted_by=granted_by,
            event="assigned",
        )
        return row

    @staticmethod
    def revoke_repo_access(
        *,
        org_id: int,
        user_id: int,
        repo_id: int,
        revoked_by: int | None = None,
    ) -> bool:
        """Remove a user's per-repo ACL row.

        Hard-delete: removes the row entirely so the user falls back to
        whatever default mode their role implies. Returns False when no
        row exists. Fork-emits an ``AccessGrantAtom`` with ``event=revoked``
        so the Brain access-audit timeline shows the revocation.
        """
        with SessionLocal() as db:
            row = (
                db.query(UserRepoACL)
                .filter(
                    UserRepoACL.org_id == org_id,
                    UserRepoACL.user_id == user_id,
                    UserRepoACL.repo_id == repo_id,
                )
                .first()
            )
            if not row:
                return False
            permission_level = row.permission_level
            repo = (
                db.query(OrgRepository)
                .filter(OrgRepository.id == repo_id)
                .first()
            )
            repo_full_name = repo.full_name if repo else f"repo:{repo_id}"
            db.delete(row)
            db.commit()
        OrganizationService._invalidate_org_permissions(org_id)
        OrganizationService._emit_access_grant_atom_safe(
            org_id=org_id,
            user_id=user_id,
            repo_full_name=repo_full_name,
            permission_level=permission_level,
            granted_by=revoked_by,
            event="revoked",
        )
        return True

    @staticmethod
    def list_user_repos(org_id: int, user_id: int) -> List[Dict[str, Any]]:
        """Return canonical ``owner/repo`` names the user can access in this org.

        Returned shape:
        ``[{"repo_id": int, "full_name": str, "permission_level": str}, ...]``

        Honors ``OrgMemberCustomRole.scope.repo_ids`` when present — when a
        custom role declares an explicit repo allowlist the result is the
        *intersection* with per-row ACLs.
        """
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.organization_id == org_id,
                    OrgMember.user_id == user_id,
                    OrgMember.is_active == True,  # noqa: E712
                )
                .first()
            )
            if not member:
                return []

            acl_rows = (
                db.query(UserRepoACL, OrgRepository)
                .join(OrgRepository, OrgRepository.id == UserRepoACL.repo_id)
                .filter(
                    UserRepoACL.org_id == org_id,
                    UserRepoACL.user_id == user_id,
                    UserRepoACL.revoked_at.is_(None),
                )
                .all()
            )
            custom_repo_ids: set[int] | None = None
            for cr in member.custom_roles or []:
                scope = cr.scope or {}
                ids = scope.get("repo_ids") if isinstance(scope, dict) else None
                if isinstance(ids, list) and ids:
                    typed: set[int] = set()
                    for value in ids:
                        try:
                            typed.add(int(value))
                        except (TypeError, ValueError):
                            continue
                    if typed:
                        custom_repo_ids = (
                            (custom_repo_ids & typed)
                            if custom_repo_ids is not None
                            else typed
                        )

            out: List[Dict[str, Any]] = []
            for acl, repo in acl_rows:
                if custom_repo_ids is not None and acl.repo_id not in custom_repo_ids:
                    continue
                out.append(
                    {
                        "repo_id": acl.repo_id,
                        "full_name": repo.full_name,
                        "permission_level": acl.permission_level,
                    }
                )
            return out

    @staticmethod
    def user_can_access_repo(org_id: int, user_id: int, repo_name: str) -> bool:
        """Return True when the user is allowed to read ``repo_name``.

        Resolution order:

        1. If the user is an owner / admin / manager → True (mode="all").
        2. If the user has zero ACL rows in this org → True (legacy mode="all").
        3. Otherwise the requested ``owner/repo`` must appear in the user's
           allowlist (and any custom-role ``scope.repo_ids`` intersection).
        """
        if not repo_name:
            return False
        repo_name_lc = repo_name.lower()
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.organization_id == org_id,
                    OrgMember.user_id == user_id,
                    OrgMember.is_active == True,  # noqa: E712
                )
                .first()
            )
            if not member:
                return False
            if OrganizationService._has_implicit_all_access(member.role):
                return True
            acl_count = (
                db.query(UserRepoACL)
                .filter(
                    UserRepoACL.org_id == org_id,
                    UserRepoACL.user_id == user_id,
                    UserRepoACL.revoked_at.is_(None),
                )
                .count()
            )
            if acl_count == 0:
                return True
        for entry in OrganizationService.list_user_repos(org_id, user_id):
            if (entry.get("full_name") or "").lower() == repo_name_lc:
                return True
        return False

    @staticmethod
    def get_repo_access_claims(org_id: int, user_id: int) -> Dict[str, Any]:
        """Compute the ``repo_scopes`` + ``repo_access_mode`` JWT block.

        Returns ``{"repo_scopes": list[str], "repo_access_mode": "all"|"allowlist"}``.
        Owners / admins / managers always get ``mode="all"`` with the full
        list of repo full-names attached (informational; the middleware
        skips the allowlist check when mode is "all"). Members without any
        ACL row also get ``mode="all"`` to preserve backwards
        compatibility — Phase H is opt-in per org.
        """
        with SessionLocal() as db:
            member = (
                db.query(OrgMember)
                .filter(
                    OrgMember.organization_id == org_id,
                    OrgMember.user_id == user_id,
                    OrgMember.is_active == True,  # noqa: E712
                )
                .first()
            )
            if not member:
                return {"repo_scopes": [], "repo_access_mode": "allowlist"}
            implicit_all = OrganizationService._has_implicit_all_access(member.role)
            all_repos = [
                r.full_name
                for r in db.query(OrgRepository)
                .filter(OrgRepository.organization_id == org_id)
                .all()
            ]
            if implicit_all:
                return {"repo_scopes": all_repos, "repo_access_mode": "all"}

            acl_rows = OrganizationService.list_user_repos(org_id, user_id)
            if not acl_rows:
                # No ACL configured for this user — preserve backwards
                # compatibility by widening to all repos in the org.
                return {"repo_scopes": all_repos, "repo_access_mode": "all"}
            scopes = sorted({r["full_name"] for r in acl_rows if r.get("full_name")})
            return {"repo_scopes": scopes, "repo_access_mode": "allowlist"}

    @staticmethod
    def _emit_access_grant_atom_safe(
        *,
        org_id: int,
        user_id: int,
        repo_full_name: str,
        permission_level: str,
        granted_by: int | None,
        event: str,
    ) -> None:
        """Best-effort AccessGrantAtom emission. Never raises."""
        try:
            from datetime import datetime, timezone

            from services.brain_bridge import fork_emit_access_grant_atom

            now_iso = datetime.now(timezone.utc).isoformat()
            payload = {
                "kind": "access_grant",
                "org_id": org_id,
                "event": event,
                "event_time": now_iso,
                "actor": str(granted_by) if granted_by is not None else "system",
                "principal": str(user_id),
                "principal_kind": "user",
                "resource_kind": "repo",
                "resource_id": repo_full_name,
                "permission_level": permission_level,
                "granted_by": str(granted_by) if granted_by is not None else None,
                "granted_at": now_iso,
                "source": "platform_acl",
            }
            fork_emit_access_grant_atom(payload)
        except Exception:
            # Brain is best-effort; never break the ACL write path.
            import logging as _logging

            _logging.getLogger(__name__).debug(
                "AccessGrantAtom fork-emit failed", exc_info=True
            )
