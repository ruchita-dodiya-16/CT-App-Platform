"""
Organization schemas - Request/Response models for organization endpoints.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field

# ========== Organization Schemas ==========


class CreateOrgRequest(BaseModel):
    """
    Request to create a new organization.

    Only users with 'organizations:create' permission can use this endpoint.
    The creator can specify owner_user_id or owner_email to set who owns the org.
    If neither is provided, the creator becomes the owner.
    """

    name: str = Field(..., min_length=2, max_length=255)
    slug: str = Field(..., min_length=2, max_length=100, pattern=r"^[a-z0-9-]+$")
    display_name: Optional[str] = None
    description: Optional[str] = None
    subscription_tier: str = Field(default="free")

    # Owner specification (optional - if not provided, creator becomes owner)
    owner_user_id: Optional[int] = Field(
        default=None, description="User ID to set as owner. If provided, this user becomes the owner."
    )
    owner_email: Optional[EmailStr] = Field(
        default=None, description="Email of user to set as owner. Used to lookup user if owner_user_id not provided."
    )

    # Initial admins (optional)
    admin_user_ids: Optional[List[int]] = Field(
        default=None, description="List of user IDs to add as admins (in addition to owner)"
    )
    admin_emails: Optional[List[EmailStr]] = Field(
        default=None, description="List of emails to add as admins (will be invited if user doesn't exist)"
    )


class UpdateOrgRequest(BaseModel):
    """Request to update organization details."""

    name: Optional[str] = None
    display_name: Optional[str] = None
    description: Optional[str] = None
    logo_url: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None


class OrgResponse(BaseModel):
    """Organization response."""

    id: int
    name: str
    slug: str
    display_name: Optional[str] = None
    description: Optional[str] = None
    logo_url: Optional[str] = None
    subscription_tier: str = "free"
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    member_count: Optional[int] = None

    class Config:
        from_attributes = True


# ========== Member Schemas ==========


class InviteMemberRequest(BaseModel):
    """Request to invite a member."""

    # EmailStr (not bare str) so a malformed address is rejected at invite time.
    # Previously any string was accepted, creating members who could never log
    # in because the login endpoint validates email format.
    email: EmailStr
    role: str = Field(default="member")
    # Authentication configuration (default: email invitation only — no user creation)
    auth_provider: Optional[str] = Field(
        default=None,
        description="Authentication method: password, github, google, sso; omit for invite-only",
    )
    password: Optional[str] = Field(
        default=None,
        description="Password for password auth (if not provided and auth_provider is password, will be auto-generated)",
    )
    generate_password: bool = Field(
        default=False, description="Auto-generate password if auth_provider is password and password not provided"
    )
    user_name: Optional[str] = Field(default=None, description="User name (required if creating new user)")
    notify_via: Optional[str] = Field(
        default=None,
        description=("Notification channel for the invite: 'slack'. Omit to skip notification."),
    )
    notify_target: Optional[str] = Field(
        default=None,
        description=("Target for notification: Slack channel or user handle (e.g. #general, @john)"),
    )


class UpdateMemberRequest(BaseModel):
    """Request to update a member."""

    role: Optional[str] = None
    can_override_settings: Optional[bool] = None
    # Group assignments
    group_ids: Optional[List[int]] = Field(default=None, description="List of group IDs to assign to the member")
    use_groups: Optional[bool] = Field(
        default=None, description="If true, member permissions are resolved from groups instead of their direct role"
    )
    # Password reset (for admins)
    password: Optional[str] = Field(default=None, description="New password to set (admin action)")
    # Auth provider change
    auth_provider: Optional[str] = Field(
        default=None, description="Change authentication method (password, google, github, sso)"
    )


class MemberResponse(BaseModel):
    """Member response."""

    id: int
    user_id: int
    organization_id: int
    role: str
    is_active: bool = True
    can_override_settings: bool = False
    joined_at: Optional[datetime] = None

    # User info
    email: Optional[str] = None
    user_name: Optional[str] = None

    class Config:
        from_attributes = True


# ========== Group Schemas (DEPRECATED) ==========
# Groups functionality has been removed. Use custom roles instead.


class CreateGroupRequest(BaseModel):
    """DEPRECATED: Groups functionality has been removed."""

    name: str = Field(default="")
    display_name: Optional[str] = None
    description: Optional[str] = None
    group_type: str = Field(default="team")
    parent_id: Optional[int] = None
    role_ids: Optional[List[int]] = None
    custom_permissions: Optional[Dict[str, List[str]]] = None


class UpdateGroupRequest(BaseModel):
    """DEPRECATED: Groups functionality has been removed."""

    display_name: Optional[str] = None
    description: Optional[str] = None
    group_type: Optional[str] = None
    role_ids: Optional[List[int]] = None
    custom_permissions: Optional[Dict[str, List[str]]] = None


class AddGroupMemberRequest(BaseModel):
    """DEPRECATED: Groups functionality has been removed."""

    member_id: int = 0
    is_leader: bool = False


class GroupResponse(BaseModel):
    """DEPRECATED: Groups functionality has been removed."""

    id: int = 0
    organization_id: int = 0
    name: str = ""
    display_name: Optional[str] = None
    description: Optional[str] = None
    group_type: str = "team"
    parent_id: Optional[int] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    member_count: Optional[int] = None

    class Config:
        from_attributes = True


# ========== Role Schemas ==========


class CreateRoleRequest(BaseModel):
    """Request to create a custom role."""

    name: str = Field(..., min_length=2, max_length=100)
    display_name: Optional[str] = None
    description: Optional[str] = None
    permissions: Dict[str, List[str]] = Field(default_factory=dict)
    priority: int = Field(default=0)


class UpdateRoleRequest(BaseModel):
    """Request to update a role (all fields optional)."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    display_name: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[Dict[str, List[str]]] = None
    priority: Optional[int] = None


class AssignRoleRequest(BaseModel):
    """Request to assign a role."""

    role_id: int
    scope: Optional[Dict[str, Any]] = Field(
        default=None, description="Optional scope for role assignment (e.g., specific repositories)"
    )


class RoleResponse(BaseModel):
    """Role response."""

    id: int
    organization_id: int
    name: str
    display_name: Optional[str] = None
    description: Optional[str] = None
    permissions: Dict[str, List[str]] = {}
    priority: int = 0
    is_system: bool = False
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ========== SSO Schemas ==========


class SSOConfigRequest(BaseModel):
    """Request to configure SSO."""

    provider: str = Field(..., pattern=r"^(saml|oidc)$")
    config: Dict[str, Any]
    domain_whitelist: Optional[List[str]] = None
    is_enabled: bool = True
    auto_provision: bool = True
    default_role: str = "member"


class SSOConfigResponse(BaseModel):
    """SSO configuration response."""

    id: int
    organization_id: int
    provider: str
    is_enabled: bool = True
    auto_provision: bool = True
    default_role: str = "member"
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ========== Settings Schemas ==========


class OrgSettingsRequest(BaseModel):
    """Request to update organization settings."""

    settings: Dict[str, Any]


class OrgSettingsResponse(BaseModel):
    """Organization settings response."""

    organization_id: int
    settings: Dict[str, Any] = {}
