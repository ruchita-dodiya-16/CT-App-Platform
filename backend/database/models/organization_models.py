"""
Organization database models - Multi-tenant enterprise support.

This module provides models for:
- Organizations (tenants)
- Organization members and their roles
- Organization-level roles and permissions
- Groups for organizing members
- Organization settings and SSO configuration
- Subscription tiers and packages
"""

import enum
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base
from database.models.project_models import project_repositories

if TYPE_CHECKING:
    from database.models.project_models import Project


# ========== Enums ==========


class OrgMemberRoleEnum(enum.Enum):
    """Built-in organization member roles."""

    OWNER = "owner"
    ADMIN = "admin"
    MANAGER = "manager"
    MEMBER = "member"
    VIEWER = "viewer"
    GUEST = "guest"


class SubscriptionTier(enum.Enum):
    """Organization subscription tiers."""

    FREE = "free"
    STARTER = "starter"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    CUSTOM = "custom"


class OrgStatus(enum.Enum):
    """Organization status."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    PENDING = "pending"
    ARCHIVED = "archived"


# ========== Organization ==========


class Organization(Base):
    """
    Organization (tenant) for multi-tenant enterprise support.
    """

    __tablename__ = "organizations"
    __table_args__ = (Index("idx_org_status", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    subscription_tier: Mapped[str] = mapped_column(String(50), nullable=False, server_default="free")
    subscription_data: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    settings: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    features: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")

    onboarded_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    onboarded_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    internal_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    # Relationships
    members: Mapped[List["OrgMember"]] = relationship(
        "OrgMember",
        back_populates="organization",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    roles: Mapped[List["OrgRole"]] = relationship(
        "OrgRole",
        back_populates="organization",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    groups: Mapped[List["OrgGroup"]] = relationship(
        "OrgGroup",
        back_populates="organization",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    sso_config: Mapped[Optional["OrgSSOConfig"]] = relationship(
        "OrgSSOConfig",
        back_populates="organization",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    repositories: Mapped[List["OrgRepository"]] = relationship(
        "OrgRepository",
        back_populates="organization",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    invitations: Mapped[List["OrgInvitation"]] = relationship(
        "OrgInvitation",
        back_populates="organization",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Organization(id={self.id}, slug='{self.slug}')>"


# ========== Organization Members ==========


class OrgMember(Base):
    """Organization membership linking users to organizations."""

    __tablename__ = "org_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        Index("idx_orgmember_org_active", "organization_id", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False, server_default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    settings: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    can_override_settings: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    # Relationships
    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="members",
        lazy="selectin",
    )
    user: Mapped["User"] = relationship(
        "User",
        back_populates="org_memberships",
        lazy="selectin",
    )
    custom_roles: Mapped[List["OrgMemberCustomRole"]] = relationship(
        "OrgMemberCustomRole",
        back_populates="member",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    group_memberships: Mapped[List["OrgGroupMember"]] = relationship(
        "OrgGroupMember",
        back_populates="member",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgMember(org={self.organization_id}, user={self.user_id})>"


# ========== Organization Roles ==========


class OrgRole(Base):
    """Custom roles defined at the organization level."""

    __tablename__ = "org_roles"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_org_role_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    permissions: Mapped[dict] = mapped_column(JSON, nullable=False, server_default="{}")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    # Relationships
    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="roles",
        lazy="selectin",
    )
    member_assignments: Mapped[List["OrgMemberCustomRole"]] = relationship(
        "OrgMemberCustomRole",
        back_populates="role",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    group_assignments: Mapped[List["OrgGroupRole"]] = relationship(
        "OrgGroupRole",
        back_populates="role",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgRole(id={self.id}, name='{self.name}')>"


class OrgMemberCustomRole(Base):
    """Assignment of custom roles to organization members."""

    __tablename__ = "org_member_custom_roles"
    __table_args__ = (UniqueConstraint("member_id", "role_id", name="uq_member_custom_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_roles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    assigned_at: Mapped[datetime] = mapped_column(server_default=func.now())
    assigned_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    member: Mapped["OrgMember"] = relationship(
        "OrgMember",
        back_populates="custom_roles",
        lazy="selectin",
    )
    role: Mapped["OrgRole"] = relationship(
        "OrgRole",
        back_populates="member_assignments",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgMemberCustomRole(member={self.member_id}, role={self.role_id})>"


# ========== Organization Groups ==========


class OrgGroup(Base):
    """Groups within an organization for organizing members."""

    __tablename__ = "org_groups"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_org_group_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    group_type: Mapped[str] = mapped_column(String(50), nullable=False, server_default="team")
    parent_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("org_groups.id", ondelete="SET NULL"), nullable=True
    )
    settings: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="groups",
        lazy="selectin",
    )
    members: Mapped[List["OrgGroupMember"]] = relationship(
        "OrgGroupMember",
        back_populates="group",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    roles: Mapped[List["OrgGroupRole"]] = relationship(
        "OrgGroupRole",
        back_populates="group",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    children: Mapped[List["OrgGroup"]] = relationship(
        "OrgGroup",
        back_populates="parent",
        remote_side=[id],
        lazy="selectin",
    )
    parent: Mapped[Optional["OrgGroup"]] = relationship(
        "OrgGroup",
        back_populates="children",
        remote_side=[parent_id],
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgGroup(id={self.id}, name='{self.name}')>"


class OrgGroupMember(Base):
    """Membership of org members in groups."""

    __tablename__ = "org_group_members"
    __table_args__ = (UniqueConstraint("group_id", "member_id", name="uq_group_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    is_leader: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())

    group: Mapped["OrgGroup"] = relationship(
        "OrgGroup",
        back_populates="members",
        lazy="selectin",
    )
    member: Mapped["OrgMember"] = relationship(
        "OrgMember",
        back_populates="group_memberships",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgGroupMember(group={self.group_id}, member={self.member_id})>"


class OrgGroupRole(Base):
    """Roles assigned to groups (inherited by all group members)."""

    __tablename__ = "org_group_roles"
    __table_args__ = (UniqueConstraint("group_id", "role_id", name="uq_group_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_roles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    assigned_at: Mapped[datetime] = mapped_column(server_default=func.now())

    group: Mapped["OrgGroup"] = relationship(
        "OrgGroup",
        back_populates="roles",
        lazy="selectin",
    )
    role: Mapped["OrgRole"] = relationship(
        "OrgRole",
        back_populates="group_assignments",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgGroupRole(group={self.group_id}, role={self.role_id})>"


# ========== Organization SSO ==========


class OrgSSOConfig(Base):
    """SSO configuration for an organization."""

    __tablename__ = "org_sso_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    provider: Mapped[str] = mapped_column(String(50), nullable=False, server_default="saml")
    config: Mapped[dict] = mapped_column(JSON, nullable=False, server_default="{}")
    domain_whitelist: Mapped[list] = mapped_column(JSON, nullable=True, server_default="[]")
    auto_provision: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    default_role: Mapped[str] = mapped_column(String(50), nullable=False, server_default="member")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="sso_config",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgSSOConfig(org={self.organization_id}, provider='{self.provider}')>"


# ========== Organization Repositories ==========


class OrgRepository(Base):
    """Repositories owned by an organization (or by a personal user when organization_id is NULL)."""

    __tablename__ = "org_repositories"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", "external_id", name="uq_org_repo"),
        Index("idx_orgrepo_org_status", "organization_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    visibility: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    default_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, server_default="active")
    settings: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    provider_metadata: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, server_default="{}")
    purposes: Mapped[List[str]] = mapped_column(
        JSON, nullable=True, server_default="[]"
    )  # ['code_assessment', 'triage'] or combinations
    last_synced: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="repositories",
        lazy="selectin",
    )
    projects: Mapped[list["Project"]] = relationship(
        "Project",
        secondary=project_repositories,
        back_populates="repositories",
        lazy="select",
    )

    def __repr__(self) -> str:
        return f"<OrgRepository(id={self.id}, full_name='{self.full_name}')>"


# ========== Organization Invitations ==========


class OrgInvitation(Base):
    """Pending invitations to join an organization."""

    __tablename__ = "org_invitations"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False, server_default="member")
    token: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    invited_by: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    organization: Mapped["Organization"] = relationship(
        "Organization",
        back_populates="invitations",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<OrgInvitation(org={self.organization_id}, email='{self.email}')>"


# Forward reference imports (at end to avoid circular imports)
from database.models.user_models import User  # noqa: F401 — needed for relationships
