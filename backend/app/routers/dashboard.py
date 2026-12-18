"""Reporting & analytics (FR-020, section 13) and feedback loop (FR-023)."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import (
    AuditEvent, ExportRecord, IngestionError, Keyword, Lead, LeadSearchMatch, SearchRun, Source, SuppressionEntry, TuningChange, User,
    utcnow,
)
from ..security import tenant_user
from ..serializers import REVIEW_OUTCOMES, iso
from ..services.extraction import INTENT_CATEGORIES, _norm
from ..services.location import LOCATION_TYPE_LABELS

router = APIRouter(prefix="/api", tags=["analytics"])

FUNNEL = ["discovered", "reviewed", "qualified", "assigned", "contacted", "converted"]


def keyword_performance(leads: list[Lead]) -> list[dict]:
    perf: dict[str, Counter] = defaultdict(Counter)
    for l in leads:
        for k in l.matched_keywords or []:
            perf[k]["matched"] += 1
            if l.review_outcome == "qualified" or l.workflow_status in ("qualified", "assigned", "contacted", "converted"):
                perf[k]["qualified"] += 1
            elif l.review_outcome == "not_relevant":
                perf[k]["not_relevant"] += 1
    out = []
    for k, c in perf.items():
        reviewed = c["qualified"] + c["not_relevant"]
        out.append({"keyword": k, "matched": c["matched"], "qualified": c["qualified"], "not_relevant": c["not_relevant"],
                    "relevance_rate": round(c["qualified"] / reviewed * 100) if reviewed else None})
    return sorted(out, key=lambda x: -x["matched"])


@router.get("/dashboard")
def dashboard(search_id: int | None = None, days: int = 30, user: User = Depends(tenant_user("dashboard.view")),
              db: Session = Depends(get_db)):
    tid = user.tenant_id
    since = utcnow() - timedelta(days=days)
    stmt = select(Lead).where(Lead.tenant_id == tid, Lead.retrieved_at >= since)
    if search_id:
        stmt = stmt.where(Lead.id.in_(select(LeadSearchMatch.lead_id).where(LeadSearchMatch.search_id == search_id)))
    all_leads = db.scalars(stmt).all()
    leads = [l for l in all_leads if not l.is_duplicate]
    sources = {s.id: s for s in db.scalars(select(Source)).all()}

    reviewed = [l for l in leads if l.review_outcome not in ("none",) or l.workflow_status != "new"]
    funnel = {
        "discovered": len(leads),
        "reviewed": len(reviewed),
        "qualified": sum(1 for l in leads if l.review_outcome == "qualified" or l.workflow_status in ("qualified", "assigned", "contacted", "converted")),
        "assigned": sum(1 for l in leads if l.owner_id),
        "contacted": sum(1 for l in leads if l.workflow_status in ("contacted", "converted")),
        "converted": sum(1 for l in leads if l.workflow_status == "converted"),
    }
    intent = Counter(l.intent_category for l in leads)
    bands = Counter(l.score_label for l in leads)
    loc_type = Counter(l.location_type for l in leads)
    locality = Counter(l.locality for l in leads if l.coords_reliable and l.locality)
    pins = Counter(l.pin for l in leads if l.pin)
    outcomes = Counter(l.review_outcome for l in leads)
    product = Counter(l.product_service or "Unidentified" for l in leads)

    src_perf = []
    for sid, s in sources.items():
        sl = [l for l in all_leads if l.source_id == sid]
        if (not sl and s.connector in ("enquiry_form", "upload")) or (s.content_kind or "signals") == "tenders":
            continue
        rev = [l for l in sl if l.review_outcome in ("qualified", "not_relevant")]
        q = sum(1 for l in sl if l.review_outcome == "qualified")
        ages = [(l.retrieved_at - l.source_published_at).total_seconds() / 3600 for l in sl if l.source_published_at]
        errs = db.scalar(select(func.count(IngestionError.id)).where(IngestionError.source_id == sid,
                                                                     IngestionError.tenant_id == tid,
                                                                     IngestionError.created_at >= since))
        cost = round(s.cost_per_1k_items * len(sl) / 1000, 2)
        src_perf.append({"source": s.name, "volume": len(sl), "duplicates": sum(1 for l in sl if l.is_duplicate),
                         "avg_signal_age_hours": round(sum(ages) / len(ages), 1) if ages else None,
                         "errors": errs, "relevance_rate": round(q / len(rev) * 100) if rev else None,
                         "est_cost": cost, "cost_per_qualified": round(cost / q, 2) if q else None,
                         "health": s.health_status})

    runs = db.scalars(select(SearchRun).where(SearchRun.tenant_id == tid, SearchRun.started_at >= since)).all()
    fetched = sum(r.stats.get("fetched", 0) for r in runs)
    ops = {
        "runs": len(runs),
        "runs_with_source_issues": sum(1 for r in runs if any(sr["status"] not in ("ok",) for sr in r.source_results)),
        "avg_processing_ms": round(sum(r.duration_ms for r in runs) / len(runs)) if runs else 0,
        "items_fetched": fetched,
        "duplicate_rate": round(sum(1 for l in all_leads if l.is_duplicate) / len(all_leads) * 100) if all_leads else 0,
        "exports": db.scalar(select(func.count(ExportRecord.id)).where(ExportRecord.tenant_id == tid, ExportRecord.created_at >= since)),
        "export_rows": db.scalar(select(func.coalesce(func.sum(ExportRecord.row_count), 0)).where(
            ExportRecord.tenant_id == tid, ExportRecord.created_at >= since)),
        "opt_out_events": db.scalar(select(func.count(AuditEvent.id)).where(
            AuditEvent.tenant_id == tid, AuditEvent.created_at >= since,
            AuditEvent.action.in_(["suppression.added", "dsr.complete"]))),
        "suppression_entries": db.scalar(select(func.count(SuppressionEntry.id)).where(SuppressionEntry.tenant_id == tid)),
        "needs_review": sum(1 for l in leads if l.needs_human_review),
    }
    reviewed_rel = [l for l in leads if l.review_outcome in ("qualified", "not_relevant")]
    kpis = {
        "leads": len(leads),
        "high_intent": sum(1 for l in leads if l.score >= 60),
        "relevance_rate": round(sum(1 for l in reviewed_rel if l.review_outcome == "qualified") / len(reviewed_rel) * 100)
        if reviewed_rel else None,
        "location_validated_rate": round(sum(1 for l in leads if l.coords_reliable and l.location_type == "service")
                                         / len(leads) * 100) if leads else None,
        "median_signal_age_hours": _median([(l.retrieved_at - l.source_published_at).total_seconds() / 3600
                                            for l in leads if l.source_published_at]),
    }
    return {
        "kpis": kpis,
        "funnel": [{"stage": s, "count": funnel[s]} for s in FUNNEL],
        "intent": [{"key": k, "label": v, "count": intent.get(k, 0)} for k, v in INTENT_CATEGORIES.items()],
        "score_bands": [{"label": b, "count": bands.get(b, 0)} for b in ("Very high", "High", "Researching", "Low")],
        "location_types": [{"key": k, "label": v, "count": loc_type.get(k, 0)} for k, v in LOCATION_TYPE_LABELS.items()],
        "localities": [{"label": k, "count": v} for k, v in locality.most_common(12)],
        "pins": [{"label": k, "count": v} for k, v in pins.most_common(10)],
        "review_outcomes": [{"key": k, "label": v, "count": outcomes.get(k, 0)} for k, v in REVIEW_OUTCOMES.items()],
        "products": [{"label": k, "count": v} for k, v in product.most_common(8)],
        "sources": src_perf,
        "keywords": keyword_performance(leads)[:15],
        "ops": ops,
        "days": days,
    }


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    m = len(xs) // 2
    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 1)


# --------------------------------------------------------------- feedback loop (FR-023)

@router.get("/tuning/suggestions")
def suggestions(user: User = Depends(tenant_user("dashboard.view")), db: Session = Depends(get_db)):
    tid = user.tenant_id
    leads = db.scalars(select(Lead).where(Lead.tenant_id == tid, Lead.is_duplicate.is_(False))).all()
    kw = {k.phrase: k for k in db.scalars(select(Keyword).where(Keyword.tenant_id == tid)).all()}
    out = []
    for p in keyword_performance(leads):
        reviewed = p["qualified"] + p["not_relevant"]
        k = kw.get(p["keyword"])
        if k and k.status == "accepted" and reviewed >= 2 and p["not_relevant"] / reviewed >= 0.6:
            out.append({"type": "disable_keyword", "keyword_id": k.id, "keyword": k.phrase,
                        "reason": f"{p['not_relevant']} of {reviewed} reviewed matches were marked not relevant"})
    # negative-term suggestions: words common in not-relevant leads but absent in qualified ones
    bad = Counter()
    good = set()
    for l in leads:
        words = set(_norm(l.evidence).split())
        if l.review_outcome == "not_relevant":
            bad.update(w for w in words if len(w) > 3)
        elif l.review_outcome == "qualified":
            good |= words
    negs = {k.phrase for k in kw.values() if k.kind == "negative"}
    for w, c in bad.most_common(20):
        if c >= 2 and w not in good and w not in negs:
            out.append({"type": "add_negative", "keyword": w,
                        "reason": f"Appears in {c} not-relevant leads and in no qualified lead"})
    return {"suggestions": out[:10]}


class ApplyIn(BaseModel):
    type: str
    keyword: str
    keyword_id: int | None = None
    reason: str = ""


@router.post("/tuning/apply")
def apply(body: ApplyIn, user: User = Depends(tenant_user("tuning.manage", "keywords.edit")), db: Session = Depends(get_db)):
    if body.type == "disable_keyword":
        k = db.get(Keyword, body.keyword_id or 0)
        if not k or k.tenant_id != user.tenant_id:
            raise HTTPException(404, "Keyword not found")
        payload = {"keyword_id": k.id, "phrase": k.phrase, "previous_status": k.status}
        k.status = "rejected"
    elif body.type == "add_negative":
        k = Keyword(tenant_id=user.tenant_id, phrase=body.keyword.lower(), kind="negative", group="Exclusions",
                    status="accepted", origin="feedback")
        db.add(k)
        db.flush()
        payload = {"keyword_id": k.id, "phrase": k.phrase}
    else:
        raise HTTPException(400, "Unknown change type")
    ch = TuningChange(tenant_id=user.tenant_id, change_type=body.type, payload=payload, reason=body.reason,
                      applied_by=user.id)
    db.add(ch)
    db.flush()
    audit(db, user, "config", "tuning.applied", "tuning", ch.id, {"type": body.type, **payload})
    db.commit()
    return {"id": ch.id}


@router.get("/tuning/changes")
def changes(user: User = Depends(tenant_user("dashboard.view")), db: Session = Depends(get_db)):
    rows = db.scalars(select(TuningChange).where(TuningChange.tenant_id == user.tenant_id)
                      .order_by(TuningChange.id.desc())).all()
    return {"changes": [{"id": c.id, "type": c.change_type, "payload": c.payload, "reason": c.reason,
                         "status": c.status, "created_at": iso(c.created_at), "reverted_at": iso(c.reverted_at)}
                        for c in rows]}


@router.post("/tuning/changes/{cid}/revert")
def revert(cid: int, user: User = Depends(tenant_user("tuning.manage", "keywords.edit")), db: Session = Depends(get_db)):
    from ..models import Tenant

    c = db.get(TuningChange, cid)
    if not c or c.tenant_id != user.tenant_id:
        raise HTTPException(404, "Change not found")
    if c.status == "reverted":
        raise HTTPException(409, "Already reverted")
    if c.change_type == "disable_keyword":
        k = db.get(Keyword, c.payload["keyword_id"])
        if k:
            k.status = c.payload.get("previous_status", "accepted")
    elif c.change_type == "add_negative":
        k = db.get(Keyword, c.payload["keyword_id"])
        if k:
            k.status = "rejected"
    elif c.change_type == "weights":
        t = db.get(Tenant, user.tenant_id)
        t.scoring_weights = c.payload["before"]
    c.status, c.reverted_at = "reverted", utcnow()
    audit(db, user, "config", "tuning.reverted", "tuning", c.id, {"type": c.change_type})
    db.commit()
    return {"id": c.id, "status": c.status}
