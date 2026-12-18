"""Platform administrator console: tenants, plans, users, platform overview."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import PLANS
from ..db import get_db
from ..models import IngestionError, Lead, SavedSearch, Source, Tenant, User
from ..security import require
from ..serializers import iso, user_dict

router = APIRouter(prefix="/api/admin", tags=["admin"])


class TenantPatch(BaseModel):
    plan: str | None = None
    status: str | None = None


@router.get("/overview")
def overview(user: User = Depends(require("platform.manage")), db: Session = Depends(get_db)):
    tenants = db.scalars(select(Tenant).order_by(Tenant.id)).all()
    rows = []
    for t in tenants:
        rows.append({
            "id": t.id, "name": t.name, "slug": t.slug, "plan": t.plan, "status": t.status, "created_at": iso(t.created_at),
            "users": db.scalar(select(func.count(User.id)).where(User.tenant_id == t.id)),
            "searches": db.scalar(select(func.count(SavedSearch.id)).where(SavedSearch.tenant_id == t.id)),
            "leads": db.scalar(select(func.count(Lead.id)).where(Lead.tenant_id == t.id)),
        })
    return {
        "tenants": rows, "plans": PLANS,
        "totals": {"tenants": len(rows), "users": db.scalar(select(func.count(User.id))),
                   "leads": db.scalar(select(func.count(Lead.id))), "sources": db.scalar(select(func.count(Source.id))),
                   "ingestion_errors": db.scalar(select(func.count(IngestionError.id)))},
    }


@router.patch("/tenants/{tid}")
def patch_tenant(tid: int, body: TenantPatch, user: User = Depends(require("platform.manage")), db: Session = Depends(get_db)):
    t = db.get(Tenant, tid)
    if not t:
        raise HTTPException(404, "Tenant not found")
    if body.plan:
        if body.plan not in PLANS:
            raise HTTPException(400, "Unknown plan")
        t.plan = body.plan
    if body.status:
        if body.status not in ("active", "suspended"):
            raise HTTPException(400, "Invalid status")
        t.status = body.status
    audit(db, user, "config", "tenant.updated", "tenant", t.id, body.model_dump(exclude_none=True), tenant_id=None)
    db.commit()
    return {"id": t.id, "plan": t.plan, "status": t.status}


@router.get("/users")
def all_users(user: User = Depends(require("platform.manage")), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.id)).all()
    tenants = {t.id: t.name for t in db.scalars(select(Tenant)).all()}
    return {"users": [{**user_dict(u), "tenant": tenants.get(u.tenant_id, "Platform")} for u in users]}


@router.patch("/users/{uid}")
def patch_user(uid: int, active: bool, user: User = Depends(require("platform.manage")), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u or u.id == user.id:
        raise HTTPException(400, "Invalid user")
    u.active = active
    audit(db, user, "config", "user.platform_updated", "user", u.id, {"active": active}, tenant_id=None)
    db.commit()
    return user_dict(u)
