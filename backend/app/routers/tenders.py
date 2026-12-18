"""Tender finder API: open public tenders for the workspace's interior work."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import Source, Tender, Tenant, User, utcnow
from ..security import tenant_user
from ..serializers import iso
from ..services import tenders as svc
from ..services.connectors import SignalItem

router = APIRouter(prefix="/api/tenders", tags=["tenders"])

DECISIONS = ["new", "shortlisted", "preparing_bid", "submitted", "won", "lost", "no_bid"]
STATUSES = ["open", "closing_soon", "deadline_unknown", "closed"]


def tender_dict(t: Tender, sources: dict[int, Source], users: dict[int, User], now: datetime) -> dict:
    days_left = round((t.deadline - now).total_seconds() / 86400, 1) if t.deadline else None
    return {
        "id": t.id, "title": t.title, "authority": t.authority, "reference_no": t.reference_no,
        "description": t.description, "document_url": t.document_url, "entry_method": t.entry_method,
        "source": sources[t.source_id].name if t.source_id in sources else
        ("Uploaded file" if t.entry_method == "upload" else "Added manually"),
        "matched_terms": t.matched_terms, "work_type": t.work_type,
        "location_text": t.location_text, "city": t.city, "locality": t.locality, "pin": t.pin,
        "pin_status": t.pin_status, "distance_km": t.distance_km, "within_service_area": t.within_service_area,
        "estimated_value": t.estimated_value, "value_display": svc.fmt_inr(t.estimated_value), "value_text": t.value_text,
        "emd_value": t.emd_value, "emd_display": svc.fmt_inr(t.emd_value), "emd_text": t.emd_text,
        "published_at": iso(t.published_at), "deadline": iso(t.deadline), "deadline_text": t.deadline_text,
        "days_left": days_left, "status": svc.status_of(t.deadline, now),
        "fit_score": t.fit_score, "fit_label": t.fit_label, "fit_factors": t.fit_factors,
        "fit_explanation": t.fit_explanation, "review_reasons": t.review_reasons,
        "decision": t.decision, "owner_id": t.owner_id, "owner": users[t.owner_id].name if t.owner_id in users else None,
        "notes": t.notes, "retrieved_at": iso(t.retrieved_at), "updated_at": iso(t.updated_at),
    }


def _maps(db: Session, tenant_id: int):
    sources = {s.id: s for s in db.scalars(select(Source)).all()}
    users = {u.id: u for u in db.scalars(select(User).where(User.tenant_id == tenant_id)).all()}
    return sources, users


def _query(db: Session, tenant_id: int, status: list[str], min_fit: int | None, q: str | None, city: str | None,
           decision: list[str], sort: str, now: datetime) -> list[Tender]:
    rows = db.scalars(select(Tender).where(Tender.tenant_id == tenant_id)).all()
    out = []
    for t in rows:
        if status and svc.status_of(t.deadline, now) not in status:
            continue
        if min_fit is not None and t.fit_score < min_fit:
            continue
        if decision and t.decision not in decision:
            continue
        if city and (t.city or "").lower() != city.lower():
            continue
        if q and q.lower() not in f"{t.title} {t.authority or ''} {t.reference_no or ''} {t.description}".lower():
            continue
        out.append(t)
    far = datetime.max
    if sort == "deadline":
        out.sort(key=lambda t: (t.deadline is None, t.deadline or far))
    elif sort == "value":
        out.sort(key=lambda t: -(t.estimated_value or 0))
    elif sort == "newest":
        out.sort(key=lambda t: t.published_at or t.retrieved_at, reverse=True)
    else:
        out.sort(key=lambda t: (-t.fit_score, t.deadline or far))
    return out


@router.get("")
def list_tenders(status: list[str] = Query(default=[]), min_fit: int | None = None, q: str | None = None,
                 city: str | None = None, decision: list[str] = Query(default=[]), sort: str = "fit",
                 user: User = Depends(tenant_user("leads.view")), db: Session = Depends(get_db)):
    now = utcnow()
    tenant = db.get(Tenant, user.tenant_id)
    rows = _query(db, user.tenant_id, status, min_fit, q, city, decision, sort, now)
    sources, users = _maps(db, user.tenant_id)
    everything = db.scalars(select(Tender).where(Tender.tenant_id == user.tenant_id)).all()
    live = [t for t in everything if svc.status_of(t.deadline, now) != "closed"]
    summary = {
        "open": sum(1 for t in live if svc.status_of(t.deadline, now) in ("open", "deadline_unknown")),
        "closing_soon": sum(1 for t in live if svc.status_of(t.deadline, now) == "closing_soon"),
        "good_fit": sum(1 for t in live if t.fit_score >= 55),
        "in_progress": sum(1 for t in everything if t.decision in ("shortlisted", "preparing_bid", "submitted")),
        "open_value": svc.fmt_inr(sum(t.estimated_value or 0 for t in live if t.fit_score >= 55) or None),
        "cities": sorted({t.city for t in everything if t.city}),
    }
    return {"items": [tender_dict(t, sources, users, now) for t in rows], "total": len(rows), "summary": summary,
            "refreshed_at": iso(tenant.tenders_refreshed_at), "prefs": svc.prefs_for(tenant),
            "decisions": DECISIONS, "statuses": STATUSES,
            "sources": [{"id": s.id, "name": s.name, "permission_status": s.permission_status,
                         "health_status": s.health_status} for s in svc.tender_sources(db)]}


@router.post("/refresh")
def refresh(user: User = Depends(tenant_user("searches.run")), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    res = svc.refresh(db, tenant)
    audit(db, user, "user_action", "tenders.refreshed", "tenant", tenant.id, {"totals": res["totals"]})
    db.commit()
    return res


class PrefsIn(BaseModel):
    min_value: float | None = Field(None, ge=0)
    max_value: float | None = Field(None, ge=0)
    include_terms: list[str] = []
    exclude_terms: list[str] = []


@router.put("/preferences")
def set_prefs(body: PrefsIn, user: User = Depends(tenant_user("searches.edit")), db: Session = Depends(get_db)):
    if body.min_value and body.max_value and body.min_value > body.max_value:
        raise HTTPException(400, "Minimum value is above the maximum")
    tenant = db.get(Tenant, user.tenant_id)
    before = svc.prefs_for(tenant)
    tenant.tender_prefs = {**body.model_dump(), "include_terms": [t.strip() for t in body.include_terms if t.strip()],
                           "exclude_terms": [t.strip() for t in body.exclude_terms if t.strip()]}
    n = svc.rescore_all(db, tenant)
    audit(db, user, "config", "tenders.preferences_changed", "tenant", tenant.id,
          {"before": before, "after": tenant.tender_prefs, "rescored": n})
    db.commit()
    return {"prefs": svc.prefs_for(tenant), "rescored": n}


class ManualIn(BaseModel):
    title: str = Field(min_length=5, max_length=500)
    authority: str = ""
    reference_no: str = ""
    location: str = ""
    deadline: datetime | None = None
    estimated_value: float | None = Field(None, ge=0)
    emd: float | None = Field(None, ge=0)
    document_url: str = ""
    description: str = ""


def _structured(title, authority, reference_no, location, deadline, value, emd) -> dict:
    d = {"title": title, "authority": authority, "reference_no": reference_no, "location": location,
         "deadline": deadline, "estimated_value": value, "emd": emd}
    return {k: v for k, v in d.items() if v not in (None, "")}


@router.post("")
def add_manual(body: ManualIn, user: User = Depends(tenant_user("searches.run")), db: Session = Depends(get_db)):
    tenant = db.get(Tenant, user.tenant_id)
    if body.document_url and not body.document_url.startswith(("https://", "http://")):
        raise HTTPException(400, "Document link must be a web URL")
    deadline = body.deadline
    if deadline and deadline.tzinfo:
        deadline = deadline.astimezone(timezone.utc).replace(tzinfo=None)
    text = ". ".join(x for x in (body.title, body.description, body.location) if x)
    item = SignalItem(ref=f"manual-{int(utcnow().timestamp() * 1000)}", text=text, published_at=utcnow(),
                      url=body.document_url or None,
                      extra=_structured(body.title, body.authority, body.reference_no, body.location,
                                        deadline.isoformat() if deadline else None, body.estimated_value, body.emd))
    outcome, t = svc.process(db, tenant, None, item, utcnow(), entry_method="manual", force=True)
    if outcome == "duplicate":
        raise HTTPException(409, f"A tender with reference {body.reference_no} is already tracked (#{t.id})")
    audit(db, user, "user_action", "tenders.added_manually", "tender", t.id, {"title": t.title[:80]})
    db.commit()
    sources, users = _maps(db, user.tenant_id)
    return tender_dict(t, sources, users, utcnow())


@router.post("/upload")
async def upload(file: UploadFile = File(...), rights_confirmed: bool = Form(False),
                 user: User = Depends(tenant_user("searches.run")), db: Session = Depends(get_db)):
    """CSV columns: ref, title, authority, reference_no, location, deadline, estimated_value, emd, url, description,
    published_at. Use files exported from portals whose terms allow it, or from a licensed tender service."""
    if not rights_confirmed:
        raise HTTPException(400, "Confirm the file comes from a source whose terms allow this use")
    raw = (await file.read()).decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(raw)))
    if len(rows) > 2000:
        raise HTTPException(400, "At most 2,000 rows per file")
    tenant = db.get(Tenant, user.tenant_id)
    now = utcnow()
    counts: dict[str, int] = {}
    for i, r in enumerate(rows):
        r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        title = r.get("title", "")
        if len(title) < 5:
            counts["invalid"] = counts.get("invalid", 0) + 1
            continue
        text = ". ".join(x for x in (title, r.get("description", ""), r.get("location", "")) if x)
        item = SignalItem(ref=r.get("ref") or f"{file.filename}:{r.get('reference_no') or i}", text=text,
                          published_at=svc.parse_time(r.get("published_at")), url=r.get("url") or None,
                          extra=_structured(title, r.get("authority"), r.get("reference_no"), r.get("location"),
                                            r.get("deadline"), r.get("estimated_value"), r.get("emd")))
        try:
            outcome, _ = svc.process(db, tenant, None, item, now, entry_method="upload", force=True)
        except Exception:
            outcome = "error"
        counts[outcome] = counts.get(outcome, 0) + 1
    audit(db, user, "user_action", "tenders.uploaded", "tenant", tenant.id, {"file": file.filename, "counts": counts})
    db.commit()
    return {"rows": len(rows), "counts": counts}


@router.get("/export")
def export(status: list[str] = Query(default=[]), min_fit: int | None = None, q: str | None = None,
           city: str | None = None, decision: list[str] = Query(default=[]), sort: str = "fit",
           user: User = Depends(tenant_user("leads.export")), db: Session = Depends(get_db)):
    now = utcnow()
    rows = _query(db, user.tenant_id, status, min_fit, q, city, decision, sort, now)
    sources, users = _maps(db, user.tenant_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = ["id", "fit_score", "fit_label", "status", "title", "authority", "reference_no", "work_type", "locality",
            "city", "distance_km", "estimated_value", "emd_value", "deadline", "days_left", "decision", "owner",
            "source", "document_url", "fit_explanation"]
    w.writerow(cols)
    for t in rows:
        d = tender_dict(t, sources, users, now)
        w.writerow([d[c] if d[c] is not None else "" for c in cols])
    audit(db, user, "user_action", "tenders.exported", "tenant", user.tenant_id, {"rows": len(rows)})
    db.commit()
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="tenders-{now:%Y%m%d}.csv"',
                             "X-Export-Rows": str(len(rows)), "X-Export-Excluded": "0"})


def _get(db: Session, user: User, tid: int) -> Tender:
    t = db.get(Tender, tid)
    if not t or t.tenant_id != user.tenant_id:
        raise HTTPException(404, "Tender not found")
    return t


@router.get("/{tid}")
def get_tender(tid: int, user: User = Depends(tenant_user("leads.view")), db: Session = Depends(get_db)):
    sources, users = _maps(db, user.tenant_id)
    return tender_dict(_get(db, user, tid), sources, users, utcnow())


class TenderPatch(BaseModel):
    decision: str | None = None
    owner_id: int | None = None
    clear_owner: bool = False
    note: str | None = Field(None, max_length=2000)


@router.patch("/{tid}")
def patch_tender(tid: int, body: TenderPatch, user: User = Depends(tenant_user("leads.review")),
                 db: Session = Depends(get_db)):
    t = _get(db, user, tid)
    changes = {}
    if body.decision is not None:
        if body.decision not in DECISIONS:
            raise HTTPException(400, "Unknown decision")
        changes["decision"] = [t.decision, body.decision]
        t.decision = body.decision
    if body.clear_owner:
        t.owner_id = None
        changes["owner"] = "cleared"
    elif body.owner_id is not None:
        owner = db.get(User, body.owner_id)
        if not owner or owner.tenant_id != user.tenant_id:
            raise HTTPException(400, "Owner must be a member of this workspace")
        t.owner_id = owner.id
        changes["owner"] = owner.id
    if body.note and body.note.strip():
        t.notes = [*(t.notes or []), {"by": user.name, "at": iso(utcnow()), "text": body.note.strip()}]
        changes["note_added"] = True
    audit(db, user, "user_action", "tenders.updated", "tender", t.id, changes)
    db.commit()
    sources, users = _maps(db, user.tenant_id)
    return tender_dict(t, sources, users, utcnow())


def due_for_refresh(tenant: Tenant, now: datetime, hours: int = 12) -> bool:
    return tenant.tenders_refreshed_at is None or now - tenant.tenders_refreshed_at >= timedelta(hours=hours)
