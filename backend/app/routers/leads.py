"""Lead inbox, evidence view, review & lead management, export (FR-012..FR-019, FR-021)."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import PLANS
from ..db import get_db
from ..models import AuditEvent, ExportRecord, Lead, LeadNote, LeadSearchMatch, SavedSearch, Source, Tenant, User, utcnow
from ..reference import postal
from ..security import decrypt, has_perm, tenant_user
from ..serializers import REVIEW_OUTCOMES, WORKFLOW_STATUSES, contactability, iso, lead_dict
from ..services.extraction import INTENT_CATEGORIES
from ..services.location import haversine_km

router = APIRouter(prefix="/api/leads", tags=["leads"])


class LeadFilters(BaseModel):
    search_id: int | None = None
    apply_search_filters: bool = False
    q: str | None = None
    intent: list[str] = []
    score_label: list[str] = []
    min_score: int | None = None
    review_outcome: list[str] = []
    workflow_status: list[str] = []
    owner_id: int | None = None
    source_id: int | None = None
    city: str | None = None
    locality: str | None = None
    pin: str | None = None
    radius_km: float | None = None
    location_type: list[str] = []
    include_unlocated: bool = True
    date_from: datetime | None = None
    date_to: datetime | None = None
    include_duplicates: bool = False
    include_suppressed: bool = True
    needs_review: bool | None = None
    sort: str = "score"


def filters_dep(
    search_id: int | None = None, apply_search_filters: bool = False, q: str | None = None,
    intent: list[str] = Query(default=[]), score_label: list[str] = Query(default=[]), min_score: int | None = None,
    review_outcome: list[str] = Query(default=[]), workflow_status: list[str] = Query(default=[]),
    owner_id: int | None = None, source_id: int | None = None, city: str | None = None, locality: str | None = None,
    pin: str | None = None, radius_km: float | None = None, location_type: list[str] = Query(default=[]),
    include_unlocated: bool = True, date_from: datetime | None = None, date_to: datetime | None = None,
    include_duplicates: bool = False, include_suppressed: bool = True, needs_review: bool | None = None,
    sort: str = "score",
) -> LeadFilters:
    return LeadFilters(**{k: v for k, v in locals().items()})


def _center(f: LeadFilters) -> tuple[float, float] | None:
    if f.pin:
        v = postal.validate_pin(f.pin)
        if v["validated"]:
            loc = v["localities"][0]
            return loc["lat"], loc["lng"]
        return None
    if f.locality:
        m = postal.find_locality(f.locality, f.city)
        if len(m) == 1:
            return m[0]["lat"], m[0]["lng"]
    return None


def query_leads(db: Session, tenant_id: int, f: LeadFilters) -> tuple[list[Lead], dict]:
    if f.search_id and f.apply_search_filters:
        s = db.get(SavedSearch, f.search_id)
        if s and s.tenant_id == tenant_id:
            f.locality = f.locality or s.locality or None
            f.city = f.city or s.city or None
            f.pin = f.pin or s.pin or None
            f.radius_km = f.radius_km or s.radius_km
            f.min_score = f.min_score if f.min_score is not None else s.min_score
            f.location_type = f.location_type or s.location_types or []
    stmt = select(Lead).where(Lead.tenant_id == tenant_id)
    if f.search_id:
        stmt = stmt.where(Lead.id.in_(select(LeadSearchMatch.lead_id).where(LeadSearchMatch.search_id == f.search_id)))
    if f.q:
        like = f"%{f.q}%"
        stmt = stmt.where(or_(Lead.evidence.ilike(like), Lead.requirement_summary.ilike(like),
                              Lead.locality.ilike(like), Lead.product_service.ilike(like)))
    if f.intent:
        stmt = stmt.where(Lead.intent_category.in_(f.intent))
    if f.score_label:
        stmt = stmt.where(Lead.score_label.in_(f.score_label))
    if f.min_score:
        stmt = stmt.where(Lead.score >= f.min_score)
    if f.review_outcome:
        stmt = stmt.where(Lead.review_outcome.in_(f.review_outcome))
    if f.workflow_status:
        stmt = stmt.where(Lead.workflow_status.in_(f.workflow_status))
    if f.owner_id:
        stmt = stmt.where(Lead.owner_id == f.owner_id)
    if f.source_id:
        stmt = stmt.where(Lead.source_id == f.source_id)
    if f.location_type:
        cond = Lead.location_type.in_(f.location_type)
        stmt = stmt.where(or_(cond, Lead.location_type == "unknown") if f.include_unlocated else cond)
    if f.date_from:
        stmt = stmt.where(Lead.source_published_at >= f.date_from)
    if f.date_to:
        stmt = stmt.where(Lead.source_published_at <= f.date_to)
    if not f.include_duplicates:
        stmt = stmt.where(Lead.is_duplicate.is_(False))
    if not f.include_suppressed:
        stmt = stmt.where(Lead.suppressed.is_(False), Lead.opted_out.is_(False))
    if f.needs_review is not None:
        stmt = stmt.where(Lead.needs_human_review.is_(f.needs_review))

    radius_info = None
    center = _center(f) if f.radius_km else None
    if not f.radius_km:
        # exact geography filters
        if f.city:
            cond = func.lower(Lead.city) == f.city.lower()
            stmt = stmt.where(or_(cond, Lead.city.is_(None)) if f.include_unlocated else cond)
        if f.locality:
            names = {m["locality"] for m in postal.find_locality(f.locality, f.city)} or {f.locality}
            cond = Lead.locality.in_(names)
            stmt = stmt.where(or_(cond, Lead.locality.is_(None)) if f.include_unlocated else cond)
        if f.pin:
            stmt = stmt.where(Lead.pin == f.pin)  # validated PINs only
    order = Lead.source_published_at.desc() if f.sort == "recent" else Lead.score.desc()
    leads = list(db.scalars(stmt.order_by(order, Lead.id.desc())).all())
    if f.radius_km:
        if center is None:
            radius_info = {"error": "Radius needs a validated locality or PIN centre point"}
            leads = []
        else:
            kept = []
            for l in leads:
                if l.coords_reliable and l.lat is not None:
                    d = haversine_km(center[0], center[1], l.lat, l.lng)
                    if d <= f.radius_km:
                        kept.append(l)
                elif f.include_unlocated and l.location_type == "unknown":
                    kept.append(l)
            leads = kept
            radius_info = {"center": center, "radius_km": f.radius_km}
    return leads, {"radius": radius_info}


def _maps(db: Session, tenant_id: int) -> tuple[dict, dict]:
    sources = {s.id: s for s in db.scalars(select(Source)).all()}
    users = {u.id: u for u in db.scalars(select(User).where(User.tenant_id == tenant_id)).all()}
    return sources, users


@router.get("")
def list_leads(f: LeadFilters = Depends(filters_dep), page: int = 1, page_size: int = Query(25, le=100),
               user: User = Depends(tenant_user("leads.view")), db: Session = Depends(get_db)):
    leads, meta = query_leads(db, user.tenant_id, f)
    total = len(leads)
    page_items = leads[(page - 1) * page_size: page * page_size]
    sources, users = _maps(db, user.tenant_id)
    return {"total": total, "page": page, "page_size": page_size, "meta": meta,
            "items": [lead_dict(l, sources, users) for l in page_items]}


@router.get("/map")
def lead_map(f: LeadFilters = Depends(filters_dep), user: User = Depends(tenant_user("leads.view", "dashboard.view")),
             db: Session = Depends(get_db)):
    leads, meta = query_leads(db, user.tenant_id, f)
    agg: dict[str, dict] = {}
    unlocated = city_only = 0
    for l in leads:
        if not l.coords_reliable:
            if l.city:
                city_only += 1
            else:
                unlocated += 1
            continue
        a = agg.setdefault(l.locality, {"locality": l.locality, "city": l.city, "lat": l.lat, "lng": l.lng,
                                        "count": 0, "score_sum": 0, "high": 0})
        a["count"] += 1
        a["score_sum"] += l.score
        a["high"] += 1 if l.score >= 60 else 0
    points = [{**a, "avg_score": round(a["score_sum"] / a["count"])} for a in agg.values()]
    return {"points": sorted(points, key=lambda x: -x["count"]), "unlocated": unlocated, "city_only": city_only,
            "meta": meta, "note": "Only leads with locality-level location quality are plotted."}


def _get(db: Session, user: User, lid: int) -> Lead:
    l = db.get(Lead, lid)
    if not l or l.tenant_id != user.tenant_id:
        raise HTTPException(404, "Lead not found")
    return l


@router.get("/{lid}")
def get_lead(lid: int, user: User = Depends(tenant_user("leads.view")), db: Session = Depends(get_db)):
    l = _get(db, user, lid)
    sources, users = _maps(db, user.tenant_id)
    reveal = has_perm(user, "leads.review") or has_perm(user, "leads.export")
    d = lead_dict(l, sources, users, detail=True, reveal_contact=reveal and contactability(l)["outreach_eligible"])
    notes = db.scalars(select(LeadNote).where(LeadNote.lead_id == l.id).order_by(LeadNote.id.desc())).all()
    d["notes"] = [{"id": n.id, "text": n.text, "user": users[n.user_id].name if n.user_id in users else "?",
                   "created_at": iso(n.created_at)} for n in notes]
    hist = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == user.tenant_id, AuditEvent.entity == "lead",
                                               AuditEvent.entity_id == str(l.id)).order_by(AuditEvent.id.desc())).all()
    d["history"] = [{"action": h.action, "user": h.user_email, "details": h.details, "at": iso(h.created_at)} for h in hist]
    dup_ids = [l.duplicate_of] if l.duplicate_of else []
    dups = db.scalars(select(Lead).where(Lead.tenant_id == user.tenant_id, Lead.duplicate_of == l.id)).all()
    d["duplicates"] = [{"id": x.id, "evidence": x.evidence[:120], "source_ref": x.source_ref} for x in dups]
    d["duplicate_parent"] = dup_ids[0] if dup_ids else None
    related = []
    if l.author_ref:
        related = db.scalars(select(Lead).where(Lead.tenant_id == user.tenant_id, Lead.author_ref == l.author_ref,
                                                Lead.source_id == l.source_id, Lead.id != l.id)).all()
    d["related"] = [{"id": x.id, "evidence": x.evidence[:120], "score": x.score} for x in related]
    audit(db, user, "user_action", "lead.viewed", "lead", l.id)
    db.commit()
    return d


class ReviewIn(BaseModel):
    outcome: str
    note: str | None = None


class LeadPatch(BaseModel):
    workflow_status: str | None = None
    owner_id: int | None = None
    clear_owner: bool = False
    next_action: str | None = None
    next_action_date: datetime | None = None


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


REVIEW_TO_WORKFLOW = {"qualified": "qualified", "not_relevant": "not_relevant", "duplicate": "closed",
                      "already_contacted": "contacted", "needs_review": "reviewed"}


@router.post("/{lid}/review")
def review(lid: int, body: ReviewIn, user: User = Depends(tenant_user("leads.review")), db: Session = Depends(get_db)):
    if body.outcome not in REVIEW_OUTCOMES or body.outcome == "none":
        raise HTTPException(400, "Invalid review outcome")
    l = _get(db, user, lid)
    before = l.review_outcome
    l.review_outcome = body.outcome
    l.reviewed_at = utcnow()
    if body.outcome != "needs_review":
        l.needs_human_review = False
    if l.workflow_status in ("new", "reviewed") or body.outcome in ("not_relevant", "duplicate"):
        l.workflow_status = REVIEW_TO_WORKFLOW[body.outcome]
    l.is_duplicate = body.outcome == "duplicate" or l.duplicate_of is not None
    if body.note:
        db.add(LeadNote(lead_id=l.id, tenant_id=l.tenant_id, user_id=user.id, text=body.note))
    audit(db, user, "user_action", "lead.reviewed", "lead", l.id, {"from": before, "to": body.outcome})
    db.commit()
    return {"id": l.id, "review_outcome": l.review_outcome, "workflow_status": l.workflow_status}


@router.patch("/{lid}")
def patch_lead(lid: int, body: LeadPatch, user: User = Depends(tenant_user("leads.assign", "leads.handoff")),
               db: Session = Depends(get_db)):
    l = _get(db, user, lid)
    changes: dict = {}
    if body.workflow_status:
        if body.workflow_status not in WORKFLOW_STATUSES:
            raise HTTPException(400, "Invalid workflow status")
        if body.workflow_status == "contacted" and not contactability(l)["outreach_eligible"]:
            raise HTTPException(409, "Contact is not permitted for this record: no consented or business-published "
                                     "contact route, or the record is suppressed. A public post is not marketing consent.")
        if not has_perm(user, "leads.assign") and body.workflow_status not in ("contacted", "converted", "closed"):
            raise HTTPException(403, "Marketing users can only record campaign hand-off outcomes")
        changes["workflow_status"] = (l.workflow_status, body.workflow_status)
        l.workflow_status = body.workflow_status
    if body.owner_id is not None or body.clear_owner:
        if not has_perm(user, "leads.assign"):
            raise HTTPException(403, "Not allowed to assign owners")
        if body.clear_owner:
            l.owner_id = None
        else:
            owner = db.get(User, body.owner_id)
            if not owner or owner.tenant_id != user.tenant_id:
                raise HTTPException(400, "Owner must be a member of this workspace")
            l.owner_id = owner.id
            if l.workflow_status in ("new", "reviewed", "qualified"):
                l.workflow_status = "assigned"
        changes["owner_id"] = l.owner_id
    if body.next_action is not None:
        l.next_action = body.next_action or None
        changes["next_action"] = l.next_action
    if body.next_action_date is not None:
        l.next_action_date = body.next_action_date
        changes["next_action_date"] = iso(l.next_action_date)
    audit(db, user, "user_action", "lead.updated", "lead", l.id, {k: str(v) for k, v in changes.items()})
    db.commit()
    sources, users = _maps(db, user.tenant_id)
    return lead_dict(l, sources, users)


@router.post("/{lid}/notes")
def add_note(lid: int, body: NoteIn, user: User = Depends(tenant_user("leads.review")), db: Session = Depends(get_db)):
    l = _get(db, user, lid)
    n = LeadNote(lead_id=l.id, tenant_id=l.tenant_id, user_id=user.id, text=body.text)
    db.add(n)
    db.flush()
    audit(db, user, "user_action", "lead.note_added", "lead", l.id)
    db.commit()
    return {"id": n.id, "text": n.text, "user": user.name, "created_at": iso(n.created_at)}


# ----------------------------------------------------------------- export

EXPORT_COLUMNS = [
    "Lead ID", "Business workspace", "Source", "Source type", "Source reference", "Source URL", "Evidence excerpt",
    "Source timestamp (UTC)", "Retrieved timestamp (UTC)", "Intent category", "Intent confidence",
    "Requirement summary (machine-generated)", "Product/service", "Budget (stated)", "Timeline (stated)",
    "Country", "State", "City", "Locality", "Location type", "Location confidence", "PIN (validated only)",
    "PIN status", "Score (ranking estimate, not purchase probability)", "Score label", "Confidence",
    "Scoring version", "Contributing factors", "Public business contact", "Volunteered contact", "Consent status",
    "Consent source", "Consent timestamp", "Consent purpose", "Consent channel", "Opt-out", "Suppressed",
    "Outreach eligible", "Review outcome", "Workflow status", "Owner", "Next action", "Contact details",
]


def _row(l: Lead, tenant: Tenant, sources: dict, users: dict, mode: str) -> list:
    c = contactability(l)
    s = sources.get(l.source_id)
    consent = l.consent or {}
    contact = ""
    if mode == "outreach" and c["outreach_eligible"]:
        raw = decrypt(l.volunteered_contact_enc)
        if raw:
            contact = "; ".join(f"{k}: {v}" for k, v in json.loads(raw).items())
        elif l.business_contact:
            contact = "; ".join(f"{k}: {v}" for k, v in l.business_contact.items())
    return [
        l.id, tenant.name, s.name if s else "", s.source_type if s else "", l.source_ref, l.source_url or "",
        l.evidence, iso(l.source_published_at) or "", iso(l.retrieved_at), INTENT_CATEGORIES.get(l.intent_category),
        l.intent_confidence, "[Machine-generated] " + l.requirement_summary, l.product_service or "", l.budget or "",
        l.timeline or "", l.country or "", l.state or "", l.city or "", l.locality or "", l.location_type,
        l.location_confidence, l.pin or "", l.pin_status, l.score, l.score_label, l.confidence, l.scoring_version,
        "; ".join(f"{x['label']} {x['points']}" for x in l.score_factors), c["public_business_contact"],
        c["volunteered_contact"], c["consent"], consent.get("source", ""), consent.get("timestamp", ""),
        consent.get("purpose", ""), consent.get("channel", ""), c["opt_out"], "yes" if l.suppressed else "no",
        "yes" if c["outreach_eligible"] else "no", REVIEW_OUTCOMES.get(l.review_outcome),
        WORKFLOW_STATUSES.get(l.workflow_status), users[l.owner_id].name if l.owner_id in users else "",
        l.next_action or "", contact,
    ]


@router.get("/export/file")
def export(fmt: str = "csv", mode: str = "research", f: LeadFilters = Depends(filters_dep),
           user: User = Depends(tenant_user("leads.export")), db: Session = Depends(get_db)):
    if fmt not in ("csv", "xlsx") or mode not in ("research", "outreach"):
        raise HTTPException(400, "fmt must be csv|xlsx and mode research|outreach")
    tenant = db.get(Tenant, user.tenant_id)
    month_start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = db.scalar(select(func.count(ExportRecord.id)).where(ExportRecord.tenant_id == tenant.id,
                                                               ExportRecord.created_at >= month_start))
    if used >= PLANS[tenant.plan]["exports_per_month"]:
        raise HTTPException(402, "Plan export quota reached for this month")
    leads, _ = query_leads(db, tenant.id, f)
    leads = [l for l in leads if not l.deidentified]
    excluded = 0
    if mode == "outreach":
        eligible = [l for l in leads if contactability(l)["outreach_eligible"]]
        excluded = len(leads) - len(eligible)
        leads = eligible
    sources, users = _maps(db, tenant.id)
    rows = [_row(l, tenant, sources, users, mode) for l in leads]
    db.add(ExportRecord(tenant_id=tenant.id, user_id=user.id, mode=mode, fmt=fmt, row_count=len(rows),
                        excluded_count=excluded, filters=json.loads(f.model_dump_json())))
    audit(db, user, "export", f"leads.exported.{mode}", "export", None,
          {"format": fmt, "rows": len(rows), "excluded_suppressed_or_not_contactable": excluded})
    db.commit()
    stamp = utcnow().strftime("%Y%m%d-%H%M")
    name = f"leads-{mode}-{stamp}.{fmt}"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(EXPORT_COLUMNS)
        w.writerows(rows)
        data = io.BytesIO(buf.getvalue().encode("utf-8-sig"))
        media = "text/csv"
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Leads"
        ws.append(EXPORT_COLUMNS)
        for r in rows:
            ws.append(r)
        meta = wb.create_sheet("About this export")
        meta.append(["Mode", mode])
        meta.append(["Generated (UTC)", iso(utcnow())])
        meta.append(["Rows", len(rows)])
        meta.append(["Excluded (suppressed / opted-out / not contactable)", excluded])
        meta.append(["Note", "Scores are ranking estimates, not purchase probabilities. A public post is not "
                             "marketing consent; contact only via permitted routes."])
        data = io.BytesIO()
        wb.save(data)
        data.seek(0)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return StreamingResponse(data, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Export-Rows": str(len(rows)),
        "X-Export-Excluded": str(excluded), "Access-Control-Expose-Headers": "X-Export-Rows, X-Export-Excluded, Content-Disposition"})
