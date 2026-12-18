"""FR-005 search setup, FR-018 scheduling, reference geography (section 10.1)."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import PLANS
from ..db import get_db
from ..models import Lead, LeadSearchMatch, SavedSearch, SearchRun, Source, Tenant, User, utcnow
from ..reference import postal
from ..security import tenant_user
from ..serializers import iso
from ..services import ingestion

router = APIRouter(prefix="/api", tags=["searches"])


class SearchIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    offering: str = ""
    source_ids: list[int] = []
    include_phrases: list[str] = []
    negative_phrases: list[str] = []
    date_range_days: int = Field(7, ge=1, le=365)
    country: str = "India"
    state: str = ""
    city: str = ""
    locality: str = ""
    pin: str = ""
    radius_km: float | None = Field(None, ge=1, le=100)
    location_types: list[str] = []
    min_score: int = Field(0, ge=0, le=100)
    schedule_hours: int | None = Field(None, ge=1, le=168)


def search_dict(s: SavedSearch, db: Session) -> dict:
    count = db.scalar(select(func.count(Lead.id)).where(
        Lead.id.in_(select(LeadSearchMatch.lead_id).where(LeadSearchMatch.search_id == s.id)), Lead.is_duplicate.is_(False)))
    last = db.scalar(select(SearchRun).where(SearchRun.search_id == s.id).order_by(SearchRun.id.desc()).limit(1))
    return {
        "id": s.id, "name": s.name, "offering": s.offering, "source_ids": s.source_ids,
        "include_phrases": s.include_phrases, "negative_phrases": s.negative_phrases,
        "date_range_days": s.date_range_days, "country": s.country, "state": s.state, "city": s.city,
        "locality": s.locality, "pin": s.pin, "radius_km": s.radius_km, "location_types": s.location_types,
        "min_score": s.min_score, "schedule_hours": s.schedule_hours, "last_run_at": iso(s.last_run_at),
        "next_run_at": iso(s.next_run_at), "lead_count": count, "created_at": iso(s.created_at),
        "last_run": run_dict(last) if last else None,
    }


def run_dict(r: SearchRun) -> dict:
    return {"id": r.id, "search_id": r.search_id, "trigger": r.trigger, "started_at": iso(r.started_at),
            "finished_at": iso(r.finished_at), "status": r.status, "stats": r.stats,
            "source_results": r.source_results, "duration_ms": r.duration_ms}


def _validate(body: SearchIn, db: Session) -> None:
    for sid in body.source_ids:
        src = db.get(Source, sid)
        if not src:
            raise HTTPException(400, f"Unknown source {sid}")
    if body.pin:
        v = postal.validate_pin(body.pin)
        if not v["valid_format"]:
            raise HTTPException(400, "Invalid PIN format")
    if body.radius_km and not (body.locality or body.pin):
        raise HTTPException(400, "Radius filtering needs a validated locality or PIN as the centre point")
    if body.locality and not postal.find_locality(body.locality, body.city or None):
        raise HTTPException(400, f"Locality '{body.locality}' not found in the reference dataset for {body.city or 'any city'}")


def _get(db: Session, user: User, sid: int) -> SavedSearch:
    s = db.get(SavedSearch, sid)
    if not s or s.tenant_id != user.tenant_id:
        raise HTTPException(404, "Search not found")
    return s


@router.get("/searches")
def list_searches(user: User = Depends(tenant_user("leads.view", "searches.edit")), db: Session = Depends(get_db)):
    ss = db.scalars(select(SavedSearch).where(SavedSearch.tenant_id == user.tenant_id).order_by(SavedSearch.id.desc())).all()
    return {"searches": [search_dict(s, db) for s in ss]}


@router.post("/searches")
def create_search(body: SearchIn, user: User = Depends(tenant_user("searches.edit")), db: Session = Depends(get_db)):
    _validate(body, db)
    t = db.get(Tenant, user.tenant_id)
    n = db.scalar(select(func.count(SavedSearch.id)).where(SavedSearch.tenant_id == t.id))
    if n >= PLANS[t.plan]["max_searches"]:
        raise HTTPException(402, "Plan limit reached for saved searches")
    s = SavedSearch(tenant_id=t.id, created_by=user.id, **body.model_dump())
    if s.schedule_hours:
        s.next_run_at = utcnow() + timedelta(hours=s.schedule_hours)
    db.add(s)
    db.flush()
    audit(db, user, "config", "search.created", "search", s.id, {"name": s.name, "sources": s.source_ids})
    db.commit()
    return search_dict(s, db)


@router.get("/searches/{sid}")
def get_search(sid: int, user: User = Depends(tenant_user("leads.view", "searches.edit")), db: Session = Depends(get_db)):
    return search_dict(_get(db, user, sid), db)


@router.put("/searches/{sid}")
def update_search(sid: int, body: SearchIn, user: User = Depends(tenant_user("searches.edit")),
                  db: Session = Depends(get_db)):
    s = _get(db, user, sid)
    _validate(body, db)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    s.next_run_at = utcnow() + timedelta(hours=s.schedule_hours) if s.schedule_hours else None
    audit(db, user, "config", "search.updated", "search", s.id, {"name": s.name})
    db.commit()
    return search_dict(s, db)


@router.delete("/searches/{sid}")
def delete_search(sid: int, user: User = Depends(tenant_user("searches.edit")), db: Session = Depends(get_db)):
    s = _get(db, user, sid)
    s.schedule_hours = None
    s.next_run_at = None
    s.name = s.name + " (archived)" if not s.name.endswith("(archived)") else s.name
    audit(db, user, "config", "search.archived", "search", s.id)
    db.commit()
    return {"archived": sid}


@router.post("/searches/{sid}/run")
def run(sid: int, user: User = Depends(tenant_user("searches.run")), db: Session = Depends(get_db)):
    s = _get(db, user, sid)
    t = db.get(Tenant, user.tenant_id)
    runs_today = db.scalar(select(func.count(SearchRun.id)).where(SearchRun.tenant_id == t.id,
                                                                  SearchRun.started_at >= utcnow() - timedelta(days=1)))
    if runs_today >= PLANS[t.plan]["runs_per_day"]:
        raise HTTPException(402, "Plan quota reached for search runs today")
    r = ingestion.run_search(db, s, "manual")
    audit(db, user, "user_action", "search.run", "search", s.id, {"run_id": r.id, "stats": r.stats})
    db.commit()
    return run_dict(r)


@router.get("/searches/{sid}/runs")
def runs(sid: int, user: User = Depends(tenant_user("leads.view", "searches.edit")), db: Session = Depends(get_db)):
    _get(db, user, sid)
    rs = db.scalars(select(SearchRun).where(SearchRun.search_id == sid).order_by(SearchRun.id.desc()).limit(20)).all()
    return {"runs": [run_dict(r) for r in rs]}


# ----------------------------------------------------------------- reference geography

@router.get("/reference/geography")
def geography(user: User = Depends(tenant_user())):
    return {"dataset": postal.DATASET_NAME, "version": postal.DATASET_VERSION, "hierarchy": postal.hierarchy()}


@router.get("/reference/pin/{pin}")
def pin_lookup(pin: str, user: User = Depends(tenant_user())):
    return postal.validate_pin(pin)
