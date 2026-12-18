"""Source registry & governance (FR-006, FR-024, section 11.3)."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import BusinessProfile, IngestionError, Lead, Source, Tenant, User, utcnow
from ..security import get_current_user, has_perm, require, tenant_user
from ..serializers import iso, source_dict
from ..services import ingestion

router = APIRouter(prefix="/api/sources", tags=["sources"])
SOURCE_TYPES = ["official_api", "licensed_provider", "public_web", "trend_data", "first_party_form", "licensed_upload"]


class SourceIn(BaseModel):
    name: str
    source_type: str
    connector: str
    owner: str = ""
    access_method: str = ""
    permitted_fields: list[str] = ["text", "timestamp", "url"]
    purpose_restrictions: str = ""
    terms_note: str = ""
    retention_days: int = 90
    rate_limit_per_hour: int = 60
    quota_daily: int = 1000
    cost_per_1k_items: float = 0.0
    legal_review_ref: str = ""
    review_date: datetime | None = None
    config: dict = {}


class SourcePatch(BaseModel):
    owner: str | None = None
    access_method: str | None = None
    permitted_fields: list[str] | None = None
    purpose_restrictions: str | None = None
    terms_note: str | None = None
    retention_days: int | None = None
    rate_limit_per_hour: int | None = None
    quota_daily: int | None = None
    cost_per_1k_items: float | None = None
    legal_review_ref: str | None = None
    review_date: datetime | None = None
    config: dict | None = None


class PermissionIn(BaseModel):
    permission_status: str  # approved | pending | expired | revoked
    legal_review_ref: str = ""
    review_date: datetime | None = None
    note: str = ""


@router.get("")
def list_sources(user: User = Depends(require("sources.view")), db: Session = Depends(get_db)):
    out = []
    for s in db.scalars(select(Source).order_by(Source.id)).all():
        ingestion.refresh_source_state(db, s)
        d = source_dict(s, include_config=has_perm(user, "sources.manage"))
        out.append(d)
    db.commit()
    return {"sources": out, "types": SOURCE_TYPES}


@router.get("/{sid}/errors")
def errors(sid: int, user: User = Depends(require("sources.view")), db: Session = Depends(get_db)):
    q = select(IngestionError).where(IngestionError.source_id == sid)
    if not has_perm(user, "sources.manage"):
        q = q.where(IngestionError.tenant_id == user.tenant_id)
    errs = db.scalars(q.order_by(IngestionError.id.desc()).limit(50)).all()
    return {"errors": [{"id": e.id, "item_ref": e.item_ref, "error": e.error, "attempts": e.attempts,
                        "created_at": iso(e.created_at)} for e in errs]}


@router.post("")
def create_source(body: SourceIn, user: User = Depends(require("sources.manage")), db: Session = Depends(get_db)):
    if body.source_type not in SOURCE_TYPES or body.connector not in ("demo_corpus", "rss", "enquiry_form", "upload"):
        raise HTTPException(400, "Invalid source type or connector")
    # New sources always start pending - collection requires an explicit approval (legal/platform review).
    s = Source(**body.model_dump(), permission_status="pending", health_status="blocked")
    db.add(s)
    db.flush()
    audit(db, user, "config", "source.created", "source", s.id, {"name": s.name, "type": s.source_type})
    db.commit()
    return source_dict(s, True)


def _get(db: Session, sid: int) -> Source:
    s = db.get(Source, sid)
    if not s:
        raise HTTPException(404, "Source not found")
    return s


@router.patch("/{sid}")
def patch_source(sid: int, body: SourcePatch, user: User = Depends(require("sources.manage")),
                 db: Session = Depends(get_db)):
    s = _get(db, sid)
    ch = body.model_dump(exclude_none=True)
    for k, v in ch.items():
        setattr(s, k, v)
    audit(db, user, "config", "source.updated", "source", s.id, {k: str(v) for k, v in ch.items()})
    db.commit()
    return source_dict(s, True)


@router.post("/{sid}/permission")
def set_permission(sid: int, body: PermissionIn, user: User = Depends(require("sources.manage", "sources.review")),
                   db: Session = Depends(get_db)):
    if body.permission_status not in ("approved", "pending", "expired", "revoked"):
        raise HTTPException(400, "Invalid permission status")
    s = _get(db, sid)
    if body.permission_status == "approved" and not (body.legal_review_ref or s.legal_review_ref):
        raise HTTPException(400, "Approval requires a legal / platform-policy review reference")
    before = s.permission_status
    s.permission_status = body.permission_status
    if body.legal_review_ref:
        s.legal_review_ref = body.legal_review_ref
    if body.review_date:
        s.review_date = body.review_date
    ingestion.refresh_source_state(db, s)
    audit(db, user, "compliance", "source.permission_changed", "source", s.id,
          {"from": before, "to": s.permission_status, "note": body.note}, tenant_id=user.tenant_id)
    db.commit()
    return source_dict(s, has_perm(user, "sources.manage"))


@router.post("/{sid}/toggle")
def toggle(sid: int, action: str, user: User = Depends(require("sources.manage", "sources.review")),
           db: Session = Depends(get_db)):
    """Kill switch / pause: action = pause | resume | disable | enable."""
    s = _get(db, sid)
    if action == "pause":
        s.health_status = "paused"
    elif action == "resume":
        s.health_status = "active"
        ingestion.refresh_source_state(db, s)
    elif action == "disable":
        s.enabled = False
        s.health_status = "blocked"
    elif action == "enable":
        s.enabled = True
        s.health_status = "active"
        ingestion.refresh_source_state(db, s)
    else:
        raise HTTPException(400, "Unknown action")
    audit(db, user, "config", f"source.{action}", "source", s.id, tenant_id=user.tenant_id)
    db.commit()
    return source_dict(s, has_perm(user, "sources.manage"))


@router.post("/{sid}/upload")
async def upload(sid: int, file: UploadFile = File(...), licence_confirmed: bool = Form(False),
                 user: User = Depends(tenant_user("searches.run")), db: Session = Depends(get_db)):
    """Ingest a licensed data file (CSV/JSON with columns: ref, text, published_at, url, author_ref)."""
    s = _get(db, sid)
    if s.connector != "upload":
        raise HTTPException(400, "This source does not accept uploads")
    if not licence_confirmed:
        raise HTTPException(400, "Confirm that you hold the documented rights to supply and process this data")
    ok, reason = ingestion.source_eligibility(s)
    if not ok:
        raise HTTPException(409, reason)
    raw = (await file.read()).decode("utf-8-sig")
    if file.filename and file.filename.lower().endswith(".json"):
        rows = json.loads(raw)
    else:
        rows = list(csv.DictReader(io.StringIO(raw)))
    tenant = db.get(Tenant, user.tenant_id)
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == tenant.id))
    include, negative = ingestion.tenant_keywords(db, tenant.id)
    now = utcnow()
    counts: dict[str, int] = {}
    for i, r in enumerate(rows[: s.quota_daily]):
        text = (r.get("text") or "").strip()
        if not text:
            counts["invalid"] = counts.get("invalid", 0) + 1
            continue
        pub = None
        if r.get("published_at"):
            try:
                pub = datetime.fromisoformat(str(r["published_at"]).replace("Z", ""))
            except ValueError:
                pub = None
        item = ingestion.SignalItem(ref=str(r.get("ref") or f"{file.filename}:{i}"), text=text, published_at=pub,
                                    url=r.get("url") or None, author_ref=r.get("author_ref") or None)
        outcome, _ = ingestion.process_item(db, tenant, s, item, None, include, negative,
                                            profile.offerings if profile else [], now)
        counts[outcome] = counts.get(outcome, 0) + 1
    s.last_success_at = now
    audit(db, user, "user_action", "source.upload_ingested", "source", s.id, {"file": file.filename, "counts": counts})
    db.commit()
    return {"counts": counts, "rows": len(rows)}


@router.get("/health/summary")
def health(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    srcs = db.scalars(select(Source)).all()
    return {"summary": {st: sum(1 for s in srcs if s.health_status == st) for st in ("active", "paused", "error", "blocked")},
            "leads_by_source": {s.name: db.query(Lead).filter(Lead.source_id == s.id,
                                                             Lead.tenant_id == user.tenant_id).count() for s in srcs}
            if user.tenant_id else {}}
