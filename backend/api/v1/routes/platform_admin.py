"""
Platform Admin API — internal CognitivTrust team endpoints.

Gated by require_platform_admin dependency which checks
profile_data.platform_role for CTAdmin / CTSales / CTSupport.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func as sa_func

from core.constants import FEATURES
from database.db import SessionLocal
from database.models.governance_models import AgentTrace
from database.models.organization_models import (
    Organization,
    OrgMember,
)
from database.models.subscription_models import (
    OrgSubscription,
    SubscriptionPlan,
)
from database.models.user_models import User
from services.brain_bridge.service import (
    backfill_outbox_from_webhook_events,
    list_outbox_events,
    requeue_outbox_events,
    serialize_outbox_event,
)
from services.rbac import get_current_user
from tasks.brain_bridge_tasks import enqueue_brain_outbox_dispatch_batch

router = APIRouter(prefix="/platform-admin")

CT_ROLES = {"CTAdmin", "CTSales", "CTSupport"}


def require_platform_admin(
    user: dict = Depends(get_current_user),
) -> dict:
    roles = set(user.get("roles") or [])
    platform_role = user.get("platform_role") or ""
    if roles & CT_ROLES or platform_role in CT_ROLES:
        return user
    raise HTTPException(
        status_code=403,
        detail="Platform admin access required",
    )


# ── Schemas ──────────────────────────────────────────


class OnboardOrgRequest(BaseModel):
    name: str
    slug: str
    display_name: Optional[str] = None
    owner_email: str
    tier: str = "free"


class PatchOrgRequest(BaseModel):
    name: Optional[str] = None
    display_name: Optional[str] = None
    status: Optional[str] = None
    subscription_tier: Optional[str] = None
    internal_notes: Optional[str] = None


class PatchSubscriptionRequest(BaseModel):
    plan_id: Optional[int] = None
    status: Optional[str] = None
    billing_cycle: Optional[str] = None
    custom_monthly_limit_usd: Optional[float] = None
    custom_daily_limit_usd: Optional[float] = None


class PatchFeaturesRequest(BaseModel):
    features: dict


class CreateUserRequest(BaseModel):
    email: str
    user_name: str
    password: Optional[str] = None
    auth_provider: str = "password"


class PatchUserRolesRequest(BaseModel):
    platform_role: Optional[str] = None


class ReplayBrainOutboxRequest(BaseModel):
    outbox_ids: Optional[list[int]] = None
    org_id: Optional[int] = None
    status: Optional[str] = None
    source: Optional[str] = None
    limit: int = 100
    dispatch: bool = True


class BackfillBrainOutboxRequest(BaseModel):
    webhook_event_ids: Optional[list[int]] = None
    org_id: Optional[int] = None
    source: Optional[str] = None
    category: Optional[str] = None
    limit: int = 100
    dispatch: bool = False


# ── Helpers ──────────────────────────────────────────


def _org_to_dict(org, member_count=None):
    d = {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "display_name": org.display_name,
        "description": org.description,
        "status": org.status,
        "subscription_tier": org.subscription_tier,
        "features": org.features or {},
        "created_at": org.created_at.isoformat() if org.created_at else None,
    }
    if member_count is not None:
        d["member_count"] = member_count
    return d


def _user_to_dict(user, memberships=None):
    d = {
        "id": user.id,
        "email": user.email,
        "user_name": user.user_name,
        "auth_provider": user.auth_provider,
        "is_active": user.is_active,
        "is_verified": user.is_verified,
        "platform_role": (user.profile_data or {}).get("platform_role"),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }
    if memberships is not None:
        d["memberships"] = memberships
    return d


def _plan_to_dict(plan):
    return {
        "id": plan.id,
        "name": plan.name,
        "display_name": plan.display_name,
        "description": plan.description,
        "plan_type": plan.plan_type,
        "price_monthly_usd": plan.price_monthly_usd,
        "price_yearly_usd": plan.price_yearly_usd,
        "monthly_usage_limit_usd": plan.monthly_usage_limit_usd,
        "max_users": plan.max_users,
        "max_repositories": plan.max_repositories,
        "features": plan.features or {},
        "is_active": plan.is_active,
        "is_public": plan.is_public,
        "sort_order": plan.sort_order,
    }


# ── Stats ────────────────────────────────────────────


@router.get("/stats")
async def get_stats(
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        total_orgs = db.query(sa_func.count(Organization.id)).scalar()
        total_users = db.query(sa_func.count(User.id)).scalar()
        active_orgs = db.query(sa_func.count(Organization.id)).filter(Organization.status == "active").scalar()
        total_traces = db.query(sa_func.count(AgentTrace.id)).scalar()
        return {
            "total_organizations": total_orgs or 0,
            "active_organizations": active_orgs or 0,
            "total_users": total_users or 0,
            "total_traces": total_traces or 0,
        }


# ── Organizations ────────────────────────────────────


@router.get("/organizations")
async def list_organizations(
    _user: dict = Depends(require_platform_admin),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    tier: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
):
    with SessionLocal() as db:
        q = db.query(Organization)
        if search:
            like = f"%{search}%"
            q = q.filter(Organization.name.ilike(like) | Organization.slug.ilike(like))
        if status:
            q = q.filter(Organization.status == status)
        if tier:
            q = q.filter(Organization.subscription_tier == tier)
        total = q.count()
        orgs = q.order_by(Organization.created_at.desc()).offset(offset).limit(limit).all()
        results = []
        for org in orgs:
            mc = (
                db.query(sa_func.count(OrgMember.id))
                .filter(
                    OrgMember.organization_id == org.id,
                    OrgMember.is_active.is_(True),
                )
                .scalar()
            )
            results.append(_org_to_dict(org, mc))
        return {
            "organizations": results,
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.get("/organizations/{org_id}")
async def get_organization(
    org_id: int,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(404, "Organization not found")
        mc = (
            db.query(sa_func.count(OrgMember.id))
            .filter(
                OrgMember.organization_id == org.id,
                OrgMember.is_active.is_(True),
            )
            .scalar()
        )
        d = _org_to_dict(org, mc)
        sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
        if sub:
            plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == sub.plan_id).first()
            d["subscription"] = {
                "id": sub.id,
                "plan_id": sub.plan_id,
                "plan_name": plan.display_name if plan else None,
                "status": sub.status,
                "billing_cycle": sub.billing_cycle,
            }
        return d


@router.post("/organizations/onboard")
async def onboard_organization(
    req: OnboardOrgRequest,
    admin: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        existing = db.query(Organization).filter(Organization.slug == req.slug).first()
        if existing:
            raise HTTPException(409, "Organization slug already exists")
        owner = db.query(User).filter(User.email == req.owner_email).first()
        if not owner:
            raise HTTPException(
                404,
                f"Owner user {req.owner_email} not found",
            )
        org = Organization(
            name=req.name,
            slug=req.slug,
            display_name=req.display_name or req.name,
            subscription_tier=req.tier,
            status="active",
            onboarded_by=admin.get("id"),
            onboarded_at=datetime.now(timezone.utc),
        )
        db.add(org)
        db.flush()
        member = OrgMember(
            organization_id=org.id,
            user_id=owner.id,
            role="owner",
            is_active=True,
        )
        db.add(member)
        db.commit()
        db.refresh(org)
        return _org_to_dict(org, 1)


@router.patch("/organizations/{org_id}")
async def update_organization(
    org_id: int,
    req: PatchOrgRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(404, "Organization not found")
        if req.name is not None:
            org.name = req.name
        if req.display_name is not None:
            org.display_name = req.display_name
        if req.status is not None:
            org.status = req.status
        if req.subscription_tier is not None:
            org.subscription_tier = req.subscription_tier
        if req.internal_notes is not None:
            org.internal_notes = req.internal_notes
        db.commit()
        db.refresh(org)
        return _org_to_dict(org)


@router.delete("/organizations/{org_id}")
async def delete_organization(
    org_id: int,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(404, "Organization not found")
        org.status = "deleted"
        db.commit()
        return {"status": "deleted", "id": org_id}


# ── Org Subscription ────────────────────────────────


@router.get("/organizations/{org_id}/subscription")
async def get_org_subscription(
    org_id: int,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
        if not sub:
            return {"subscription": None}
        plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == sub.plan_id).first()
        return {
            "subscription": {
                "id": sub.id,
                "plan_id": sub.plan_id,
                "plan_name": plan.display_name if plan else None,
                "plan_type": plan.plan_type if plan else None,
                "status": sub.status,
                "billing_cycle": sub.billing_cycle,
                "custom_monthly_limit_usd": sub.custom_monthly_limit_usd,
                "custom_daily_limit_usd": sub.custom_daily_limit_usd,
                "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
                "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            }
        }


@router.patch("/organizations/{org_id}/subscription")
async def update_org_subscription(
    org_id: int,
    req: PatchSubscriptionRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
        if not sub:
            raise HTTPException(404, "No subscription found for this org")
        if req.plan_id is not None:
            sub.plan_id = req.plan_id
        if req.status is not None:
            sub.status = req.status
        if req.billing_cycle is not None:
            sub.billing_cycle = req.billing_cycle
        if req.custom_monthly_limit_usd is not None:
            sub.custom_monthly_limit_usd = req.custom_monthly_limit_usd
        if req.custom_daily_limit_usd is not None:
            sub.custom_daily_limit_usd = req.custom_daily_limit_usd
        db.commit()
        return {"status": "updated"}


# ── Org Features ─────────────────────────────────────


@router.get("/organizations/{org_id}/features")
async def get_org_features(
    org_id: int,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(404, "Organization not found")
        current = org.features or {}
        result = {}
        for key, info in FEATURES.items():
            result[key] = {
                "name": info["name"],
                "description": info["description"],
                "tiers": info["tiers"],
                "enabled": current.get(key, True),
            }
        return {"features": result}


@router.patch("/organizations/{org_id}/features")
async def update_org_features(
    org_id: int,
    req: PatchFeaturesRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(404, "Organization not found")
        current = dict(org.features or {})
        for k, v in req.features.items():
            if k in FEATURES:
                current[k] = bool(v)
        org.features = current
        db.commit()
        return {"features": org.features}


# ── Users ────────────────────────────────────────────


@router.get("/users")
async def list_users(
    _user: dict = Depends(require_platform_admin),
    search: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0, ge=0),
):
    with SessionLocal() as db:
        q = db.query(User)
        if search:
            like = f"%{search}%"
            q = q.filter(User.email.ilike(like) | User.user_name.ilike(like))
        total = q.count()
        users = q.order_by(User.created_at.desc()).offset(offset).limit(limit).all()
        results = []
        for u in users:
            memberships = []
            for m in u.org_memberships or []:
                org = m.organization
                memberships.append(
                    {
                        "org_id": m.organization_id,
                        "org_name": org.name if org else None,
                        "role": m.role,
                        "is_active": m.is_active,
                    }
                )
            results.append(_user_to_dict(u, memberships))
        return {
            "users": results,
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.get("/users/{user_id}")
async def get_user(
    user_id: int,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(404, "User not found")
        memberships = []
        for m in user.org_memberships or []:
            org = m.organization
            memberships.append(
                {
                    "org_id": m.organization_id,
                    "org_name": org.name if org else None,
                    "role": m.role,
                    "is_active": m.is_active,
                }
            )
        return _user_to_dict(user, memberships)


@router.post("/users")
async def create_user(
    req: CreateUserRequest,
    _user: dict = Depends(require_platform_admin),
):
    from passlib.context import CryptContext

    pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
    with SessionLocal() as db:
        existing = db.query(User).filter(User.email == req.email).first()
        if existing:
            raise HTTPException(409, "Email already exists")
        user = User(
            email=req.email,
            user_name=req.user_name,
            auth_provider=req.auth_provider,
            is_active=True,
            is_verified=True,
            profile_data={},
        )
        if req.password:
            user.password_hash = pwd_ctx.hash(req.password)
        db.add(user)
        db.commit()
        db.refresh(user)
        return _user_to_dict(user)


@router.patch("/users/{user_id}/roles")
async def update_user_roles(
    user_id: int,
    req: PatchUserRolesRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(404, "User not found")
        if req.platform_role is not None:
            if req.platform_role and req.platform_role not in CT_ROLES:
                raise HTTPException(
                    400,
                    f"Invalid role. Must be one of: {', '.join(CT_ROLES)} or empty",
                )
            profile = dict(user.profile_data or {})
            if req.platform_role:
                profile["platform_role"] = req.platform_role
            else:
                profile.pop("platform_role", None)
            user.profile_data = profile
        db.commit()
        db.refresh(user)
        return _user_to_dict(user)


# ── Subscription Plans ───────────────────────────────


@router.get("/subscription-plans")
async def list_subscription_plans(
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        plans = db.query(SubscriptionPlan).order_by(SubscriptionPlan.sort_order).all()
        return {"plans": [_plan_to_dict(p) for p in plans]}


# ── Brain Bridge Ops ─────────────────────────────────


@router.get("/brain-outbox")
async def list_brain_outbox(
    _user: dict = Depends(require_platform_admin),
    status: Optional[str] = Query(None),
    org_id: Optional[int] = Query(None),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    with SessionLocal() as db:
        rows, total = list_outbox_events(
            db,
            status=status,
            org_id=org_id,
            source=source,
            category=category,
            limit=limit,
            offset=offset,
        )
        return {
            "events": [serialize_outbox_event(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.post("/brain-outbox/replay")
async def replay_brain_outbox(
    req: ReplayBrainOutboxRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        outbox_ids = requeue_outbox_events(
            db,
            outbox_ids=req.outbox_ids,
            org_id=req.org_id,
            status=req.status,
            source=req.source,
            limit=req.limit,
        )
    if req.dispatch and outbox_ids:
        enqueue_brain_outbox_dispatch_batch.delay(outbox_ids)
    return {
        "requeued": len(outbox_ids),
        "outbox_ids": outbox_ids,
        "dispatch_enqueued": bool(req.dispatch and outbox_ids),
    }


@router.post("/brain-outbox/backfill")
async def backfill_brain_outbox(
    req: BackfillBrainOutboxRequest,
    _user: dict = Depends(require_platform_admin),
):
    with SessionLocal() as db:
        result = backfill_outbox_from_webhook_events(
            db,
            webhook_event_ids=req.webhook_event_ids,
            org_id=req.org_id,
            source=req.source,
            category=req.category,
            limit=req.limit,
        )
    if req.dispatch and result["outbox_ids"]:
        enqueue_brain_outbox_dispatch_batch.delay(result["outbox_ids"])
        result["dispatch_enqueued"] = True
    else:
        result["dispatch_enqueued"] = False
    return result


# ── Usage Analytics ──────────────────────────────────


@router.get("/usage-analytics")
async def get_usage_analytics(
    _user: dict = Depends(require_platform_admin),
    days: int = Query(30, ge=1, le=365),
):
    from datetime import timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with SessionLocal() as db:
        total_traces = db.query(sa_func.count(AgentTrace.id)).filter(AgentTrace.created_at >= cutoff).scalar() or 0
        by_org = (
            db.query(
                AgentTrace.org_id,
                sa_func.count(AgentTrace.id).label("cnt"),
            )
            .filter(AgentTrace.created_at >= cutoff)
            .group_by(AgentTrace.org_id)
            .order_by(sa_func.count(AgentTrace.id).desc())
            .limit(20)
            .all()
        )
        org_ids = [r[0] for r in by_org]
        orgs_map = {}
        if org_ids:
            orgs_q = db.query(Organization.id, Organization.name).filter(Organization.id.in_(org_ids)).all()
            orgs_map = {r[0]: r[1] for r in orgs_q}
        by_agent = (
            db.query(
                AgentTrace.agent_name,
                sa_func.count(AgentTrace.id).label("cnt"),
            )
            .filter(AgentTrace.created_at >= cutoff)
            .group_by(AgentTrace.agent_name)
            .order_by(sa_func.count(AgentTrace.id).desc())
            .all()
        )
        by_verdict = (
            db.query(
                AgentTrace.verdict,
                sa_func.count(AgentTrace.id).label("cnt"),
            )
            .filter(AgentTrace.created_at >= cutoff)
            .group_by(AgentTrace.verdict)
            .all()
        )
        return {
            "period_days": days,
            "total_traces": total_traces,
            "by_organization": [
                {
                    "org_id": r[0],
                    "org_name": orgs_map.get(r[0], "Unknown"),
                    "trace_count": r[1],
                }
                for r in by_org
            ],
            "by_agent": [{"agent": r[0] or "unknown", "count": r[1]} for r in by_agent],
            "by_verdict": [{"verdict": r[0], "count": r[1]} for r in by_verdict],
        }
