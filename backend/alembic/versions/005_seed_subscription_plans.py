"""Seed subscription plans and backfill user/org subscriptions.

Ensures every user and organization has an active subscription
linked to the Free plan, enabling cost tracking from day one.

Revision ID: 005_seed_subscription_plans
Revises: 004_add_documents_links_webhooks
"""

import json
from datetime import datetime, timedelta

from sqlalchemy import text

from alembic import op

revision = "005_seed_subscription_plans"
down_revision = "004_add_documents_links_webhooks"


PLANS = [
    {
        "name": "free",
        "display_name": "Free",
        "description": "For individuals and small teams getting started",
        "plan_type": "free",
        "price_monthly_usd": 0,
        "price_yearly_usd": 0,
        "monthly_usage_limit_usd": 10,
        "daily_usage_limit_usd": 1,
        "max_users": 5,
        "max_repositories": 10,
        "max_organizations": 1,
        "features": json.dumps(
            {
                "sso_enabled": False,
                "max_custom_roles": 0,
            }
        ),
        "is_active": True,
        "is_public": True,
        "sort_order": 0,
    },
    {
        "name": "starter",
        "display_name": "Starter",
        "description": "For growing teams that need more capacity",
        "plan_type": "starter",
        "price_monthly_usd": 49,
        "price_yearly_usd": 470,
        "monthly_usage_limit_usd": 100,
        "daily_usage_limit_usd": 10,
        "max_users": 25,
        "max_repositories": 50,
        "max_organizations": 3,
        "features": json.dumps(
            {
                "sso_enabled": False,
                "max_custom_roles": 5,
            }
        ),
        "is_active": True,
        "is_public": True,
        "sort_order": 1,
    },
    {
        "name": "professional",
        "display_name": "Professional",
        "description": "Advanced features and higher limits",
        "plan_type": "professional",
        "price_monthly_usd": 199,
        "price_yearly_usd": 1910,
        "monthly_usage_limit_usd": 500,
        "daily_usage_limit_usd": 50,
        "max_users": 100,
        "max_repositories": None,
        "max_organizations": 10,
        "features": json.dumps(
            {
                "sso_enabled": True,
                "max_custom_roles": 20,
            }
        ),
        "is_active": True,
        "is_public": True,
        "sort_order": 2,
    },
    {
        "name": "enterprise",
        "display_name": "Enterprise",
        "description": "Custom limits, SLA, and dedicated support",
        "plan_type": "enterprise",
        "price_monthly_usd": 0,
        "price_yearly_usd": 0,
        "monthly_usage_limit_usd": None,
        "daily_usage_limit_usd": None,
        "max_users": None,
        "max_repositories": None,
        "max_organizations": None,
        "features": json.dumps(
            {
                "sso_enabled": True,
                "max_custom_roles": -1,
            }
        ),
        "is_active": True,
        "is_public": False,
        "sort_order": 3,
    },
]


def upgrade():
    conn = op.get_bind()

    # Guard: skip if subscription_plans table doesn't exist yet
    # (can happen if DB was partially migrated or stamped)
    table_check = conn.execute(
        text("SELECT EXISTS (  SELECT 1 FROM information_schema.tables  WHERE table_name = 'subscription_plans')")
    ).scalar()
    if not table_check:
        import warnings

        warnings.warn("subscription_plans table missing; skipping seed data (run migration 001 first)")
        return

    # 1. Seed subscription plans (idempotent)
    for plan in PLANS:
        existing = conn.execute(
            text("SELECT id FROM subscription_plans WHERE name = :n"),
            {"n": plan["name"]},
        ).fetchone()
        if existing:
            continue
        conn.execute(
            text("""
                INSERT INTO subscription_plans
                    (name, display_name, description, plan_type,
                     price_monthly_usd, price_yearly_usd,
                     monthly_usage_limit_usd, daily_usage_limit_usd,
                     max_users, max_repositories, max_organizations,
                     features, is_active, is_public, sort_order)
                VALUES
                    (:name, :display_name, :description, :plan_type,
                     :price_monthly_usd, :price_yearly_usd,
                     :monthly_usage_limit_usd, :daily_usage_limit_usd,
                     :max_users, :max_repositories, :max_organizations,
                     :features, :is_active, :is_public, :sort_order)
            """),
            plan,
        )

    # 2. Find the free plan id
    free_row = conn.execute(text("SELECT id FROM subscription_plans WHERE plan_type = 'free' LIMIT 1")).fetchone()
    if not free_row:
        return
    free_plan_id = free_row[0]

    now = datetime.utcnow()
    period_end = now + timedelta(days=30)

    # 3. Backfill UserSubscription for users without one
    users_without_sub = conn.execute(
        text("""
        SELECT u.id FROM users u
        LEFT JOIN user_subscriptions us ON us.user_id = u.id
        WHERE us.id IS NULL
    """)
    ).fetchall()
    for (uid,) in users_without_sub:
        conn.execute(
            text("""
                INSERT INTO user_subscriptions
                    (user_id, plan_id, billing_cycle,
                     current_period_start, current_period_end, status)
                VALUES (:uid, :pid, 'monthly', :start, :end, 'active')
            """),
            {"uid": uid, "pid": free_plan_id, "start": now, "end": period_end},
        )

    # 4. Backfill OrgSubscription for orgs without one
    orgs_without_sub = conn.execute(
        text("""
        SELECT o.id FROM organizations o
        LEFT JOIN org_subscriptions os ON os.organization_id = o.id
        WHERE os.id IS NULL
    """)
    ).fetchall()
    for (oid,) in orgs_without_sub:
        conn.execute(
            text("""
                INSERT INTO org_subscriptions
                    (organization_id, plan_id, billing_cycle,
                     current_period_start, current_period_end, status)
                VALUES (:oid, :pid, 'monthly', :start, :end, 'active')
            """),
            {"oid": oid, "pid": free_plan_id, "start": now, "end": period_end},
        )


def downgrade():
    conn = op.get_bind()
    conn.execute(
        text(
            "DELETE FROM org_subscriptions WHERE plan_id IN "
            "(SELECT id FROM subscription_plans WHERE name IN "
            "('free','starter','professional','enterprise'))"
        )
    )
    conn.execute(
        text(
            "DELETE FROM user_subscriptions WHERE plan_id IN "
            "(SELECT id FROM subscription_plans WHERE name IN "
            "('free','starter','professional','enterprise'))"
        )
    )
    conn.execute(text("DELETE FROM subscription_plans WHERE name IN ('free','starter','professional','enterprise')"))
