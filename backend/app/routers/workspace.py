"""Business profile (FR-002), team & roles, scoring weights, plan usage."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import DEFAULT_SCORING_WEIGHTS, PLANS, settings
from ..db import get_db
from ..models import BusinessProfile, ExportRecord, SavedSearch, SearchRun, Tenant, TuningChange, User, utcnow
from ..reference import postal
from ..security import ROLES, new_token, tenant_user
from ..serializers import user_dict
from ..services.keywords import INDUSTRIES

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


class ServiceArea(BaseModel):
    country: str = "India"
    state: str = ""
    city: str = ""
    locality: str = ""
    pin: str = ""
    radius_km: float | None = None


class ProfileIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    industry: str
    offerings: list[str] = []
    description: str = ""
    ideal_customer: str = ""
    website: str = ""
    service_areas: list[ServiceArea] = []


def _profile_dict(p: BusinessProfile) -> dict:
    return {"company_name": p.company_name, "industry": p.industry, "offerings": p.offerings,
            "description": p.description, "ideal_customer": p.ideal_customer, "website": p.website,
            "service_areas": p.service_areas}


@router.get("/profile")
def get_profile(user: User = Depends(tenant_user()), db: Session = Depends(get_db)):
    p = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == user.tenant_id))
    return {"profile": _profile_dict(p), "industries": {k: v["label"] for k, v in INDUSTRIES.items()}}


@router.put("/profile")
def put_profile(body: ProfileIn, user: User = Depends(tenant_user("profile.edit")), db: Session = Depends(get_db)):
    p = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == user.tenant_id))
    areas = []
    for a in body.service_areas:
        ad = a.model_dump()
        if a.pin:
            v = postal.validate_pin(a.pin)
            ad["pin_status"] = "validated" if v["validated"] else "unverified"
        areas.append(ad)
    p.company_name, p.industry = body.company_name, body.industry
    p.offerings = [o.strip() for o in body.offerings if o.strip()]
    p.description, p.ideal_customer, p.website, p.service_areas = body.description, body.ideal_customer, body.website, areas
    audit(db, user, "config", "profile.updated", "business_profile", p.id,
          {"offerings": len(p.offerings), "service_areas": len(areas)})
    db.commit()
    return {"profile": _profile_dict(p)}


# ------------------------------------------------------------------ team

class InviteIn(BaseModel):
    email: EmailStr
    name: str
    role: str


class UserUpdateIn(BaseModel):
    role: str | None = None
    active: bool | None = None


@router.get("/users")
def list_users(user: User = Depends(tenant_user()), db: Session = Depends(get_db)):
    users = db.scalars(select(User).where(User.tenant_id == user.tenant_id).order_by(User.id)).all()
    return {"users": [user_dict(u) for u in users]}


@router.post("/users")
def invite_user(body: InviteIn, user: User = Depends(tenant_user("users.manage")), db: Session = Depends(get_db)):
    if body.role not in ROLES or body.role == "platform_admin":
        raise HTTPException(400, "Invalid role")
    tenant = db.get(Tenant, user.tenant_id)
    count = db.scalar(select(func.count(User.id)).where(User.tenant_id == tenant.id, User.active.is_(True)))
    if count >= PLANS[tenant.plan]["max_users"]:
        raise HTTPException(402, f"Plan limit reached ({PLANS[tenant.plan]['max_users']} users)")
    if db.scalar(select(User.id).where(User.email == body.email.lower())):
        raise HTTPException(409, "Email already in use")
    token = new_token()
    u = User(tenant_id=tenant.id, email=body.email.lower(), name=body.name, role=body.role,
             reset_token=token, reset_expires=utcnow() + timedelta(days=7))
    db.add(u)
    db.flush()
    audit(db, user, "config", "user.invited", "user", u.id, {"role": body.role})
    db.commit()
    out = {"user": user_dict(u)}
    if settings.dev_mode:
        out["dev_invite_token"] = token
    return out


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserUpdateIn, user: User = Depends(tenant_user("users.manage")),
                db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u or u.tenant_id != user.tenant_id:
        raise HTTPException(404, "User not found")
    if u.id == user.id and (body.active is False or (body.role and body.role != u.role)):
        raise HTTPException(400, "You cannot change your own role or deactivate yourself")
    if body.role:
        if body.role not in ROLES or body.role == "platform_admin":
            raise HTTPException(400, "Invalid role")
        u.role = body.role
    if body.active is not None:
        u.active = body.active
    audit(db, user, "config", "user.updated", "user", u.id, body.model_dump(exclude_none=True))
    db.commit()
    return {"user": user_dict(u)}


# ------------------------------------------------------------------ scoring weights

class WeightsIn(BaseModel):
    weights: dict[str, float]
    reason: str = ""


@router.get("/scoring")
def get_scoring(user: User = Depends(tenant_user()), db: Session = Depends(get_db)):
    t = db.get(Tenant, user.tenant_id)
    return {"weights": {**DEFAULT_SCORING_WEIGHTS, **(t.scoring_weights or {})}, "defaults": DEFAULT_SCORING_WEIGHTS,
            "scoring_version": settings.scoring_version,
            "note": "Weights are configurable hypotheses to be calibrated with pilot feedback. "
                    "Changes apply to newly scored records; each lead stores the weights version used."}


@router.put("/scoring")
def put_scoring(body: WeightsIn, user: User = Depends(tenant_user("tuning.manage")), db: Session = Depends(get_db)):
    if set(body.weights) - set(DEFAULT_SCORING_WEIGHTS):
        raise HTTPException(400, "Unknown scoring factor")
    if any(v < 0 or v > 100 for v in body.weights.values()):
        raise HTTPException(400, "Weights must be between 0 and 100")
    w = {**DEFAULT_SCORING_WEIGHTS, **body.weights}
    if w["repeated_signals"] > w["explicit_need"]:
        raise HTTPException(400, "Guardrail: repeated/engagement signals may not outweigh explicit stated need")
    t = db.get(Tenant, user.tenant_id)
    before = {**DEFAULT_SCORING_WEIGHTS, **(t.scoring_weights or {})}
    t.scoring_weights = w
    db.add(TuningChange(tenant_id=t.id, change_type="weights", payload={"before": before, "after": w},
                        reason=body.reason or "Manual weight change", applied_by=user.id))
    audit(db, user, "config", "scoring.weights_updated", "tenant", t.id, {"before": before, "after": w})
    db.commit()
    return {"weights": w}


@router.get("/usage")
def usage(user: User = Depends(tenant_user()), db: Session = Depends(get_db)):
    t = db.get(Tenant, user.tenant_id)
    plan = PLANS[t.plan]
    now = utcnow()
    day_ago = now - timedelta(days=1)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return {
        "plan": t.plan, "limits": plan,
        "used": {
            "users": db.scalar(select(func.count(User.id)).where(User.tenant_id == t.id, User.active.is_(True))),
            "searches": db.scalar(select(func.count(SavedSearch.id)).where(SavedSearch.tenant_id == t.id)),
            "runs_today": db.scalar(select(func.count(SearchRun.id)).where(SearchRun.tenant_id == t.id,
                                                                           SearchRun.started_at >= day_ago)),
            "exports_this_month": db.scalar(select(func.count(ExportRecord.id)).where(
                ExportRecord.tenant_id == t.id, ExportRecord.created_at >= month_start)),
        },
    }
