"""
Subscription and usage-limit models (subscription_plans, org/user subscriptions).

Aligned with alembic 016_add_subscription_usage_tables and 032 column additions.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    plan_type: Mapped[str] = mapped_column(String(50), nullable=False, server_default="free")
    price_monthly_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    price_yearly_usd: Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    monthly_usage_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    daily_usage_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    caa_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pea_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    taa_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    project_analysis_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_users: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_repositories: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_organizations: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    features: Mapped[dict] = mapped_column(JSON, nullable=False, server_default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class UserSubscription(Base):
    __tablename__ = "user_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscription_plans.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    custom_monthly_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    custom_daily_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    billing_cycle: Mapped[str] = mapped_column(String(20), nullable=False, server_default="monthly")
    current_period_start: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class OrgSubscription(Base):
    __tablename__ = "org_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscription_plans.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    custom_monthly_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    custom_daily_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    billing_cycle: Mapped[str] = mapped_column(String(20), nullable=False, server_default="monthly")
    current_period_start: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class OrgMemberUsageLimit(Base):
    __tablename__ = "org_member_usage_limits"
    __table_args__ = (UniqueConstraint("org_subscription_id", "member_id", name="uq_member_limit"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_subscription_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_subscriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("org_members.id", ondelete="CASCADE"), nullable=False, index=True
    )
    monthly_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    daily_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    caa_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pea_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    taa_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    project_analysis_limit_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    set_by: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
