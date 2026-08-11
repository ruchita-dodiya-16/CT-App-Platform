"""
Authentication schemas - Request/Response models for auth endpoints.
"""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field

# ========== Request Schemas ==========


class SignupRequest(BaseModel):
    """User signup request."""

    email: EmailStr
    password: str = Field(..., min_length=8)
    user_name: str = Field(..., min_length=2, max_length=100)


class LoginRequest(BaseModel):
    """User login request."""

    email: EmailStr
    password: str
    org_slug: Optional[str] = Field(default=None, description="Optional organization slug for org-context login")


class SwitchOrgRequest(BaseModel):
    """Request to switch organization context."""

    org_slug: str = Field(..., min_length=2, max_length=100)


class RefreshTokenRequest(BaseModel):
    """Request to refresh access token."""

    refresh_token: str


# ========== Response Schemas ==========


class UserResponse(BaseModel):
    """User information response."""

    id: int
    email: str
    user_name: str
    auth_provider: str = "password"
    roles: List[str] = []
    is_active: bool = True
    is_verified: bool = False
    created_at: Optional[datetime] = None

    # Organization context (if in org)
    org_id: Optional[int] = None
    org_role: Optional[str] = None
    org_name: Optional[str] = None

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    """JWT token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = 86400  # 24 hours in seconds


class LoginResponse(BaseModel):
    """Login response with user and token."""

    message: str = "Login successful"
    user: UserResponse
    token: str


class OrgListItem(BaseModel):
    """Organization list item for my-organizations endpoint."""

    id: int
    name: str
    slug: str
    display_name: Optional[str] = None
    role: str
    is_owner: bool = False


class MyOrganizationsResponse(BaseModel):
    """Response for listing user's organizations."""

    organizations: List[OrgListItem]
