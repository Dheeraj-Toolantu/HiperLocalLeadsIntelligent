"""Suppression / opt-out (FR-021), data-subject requests (11.2), audit trail (FR-022), retention."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import AuditEvent, DataSubjectRequest, Lead, SuppressionEntry, User, utcnow
from ..security import decrypt, encrypt, has_perm, identifier_hash, mask, normalise_identifier, require, tenant_user
from ..serializers import iso
from ..services import ingestion

router = APIRouter(prefix="/api/compliance", tags=["compliance"])
KINDS = ("email", "phone", "author_ref", "source_url")


def sup_dict(s: SuppressionEntry) -> dict:
    return {"id": s.id, "kind": s.kind, "label": s.label, "reason": s.reason, "block_ingestion": s.block_ingestion,
            "scope": "global" if s.tenant_id is None else "workspace", "created_at": iso(s.created_at)}


def _matching_leads(db: Session, tenant_id: int | None, kind: str, value: str) -> list[Lead]:
    stmt = select(Lead)
    if tenant_id is not None:
        stmt = stmt.where(Lead.tenant_id == tenant_id)
    norm = normalise_identifier(kind, value)
    if kind == "author_ref":
        stmt = stmt.where(Lead.author_ref.is_not(None))
        return [l for l in db.scalars(stmt).all() if normalise_identifier("author_ref", l.author_ref) == norm]
    if kind == "source_url":
        stmt = stmt.where(Lead.source_url.is_not(None))
        return [l for l in db.scalars(stmt).all() if normalise_identifier("source_url", l.source_url) == norm]
    # email / phone: only in encrypted volunteered contact
    out = []
    for l in db.scalars(stmt.where(Lead.volunteered_contact_enc.is_not(None))).all():
        raw = decrypt(l.volunteered_contact_enc) or ""
        import json
        c = json.loads(raw) if raw else {}
        if c.get(kind) and normalise_identifier(kind, c[kind]) == norm:
            out.append(l)
    return out


def apply_suppression(db: Session, tenant_id: int | None, kind: str, value: str, reason: str, block: bool,
                      user: User | None) -> tuple[SuppressionEntry, int]:
    h = identifier_hash(kind, value)
    entry = db.scalar(select(SuppressionEntry).where(SuppressionEntry.value_hash == h,
                                                     SuppressionEntry.tenant_id.is_(tenant_id) if tenant_id is None
                                                     else SuppressionEntry.tenant_id == tenant_id))
    if not entry:
        entry = SuppressionEntry(tenant_id=tenant_id, kind=kind, value_hash=h, label=mask(kind, value), reason=reason,
                                 block_ingestion=block, created_by=user.id if user else None)
        db.add(entry)
    elif block:
        entry.block_ingestion = True
    leads = _matching_leads(db, tenant_id, kind, value)
    for l in leads:
        l.suppressed = True
        l.opted_out = True
        if l.consent_status == "granted":
            l.consent_status = "withdrawn"
        # block re-ingestion of the same content for deletion requests
        if block:
            db.add(SuppressionEntry(tenant_id=tenant_id, kind="content",
                                    value_hash=identifier_hash("content", l.content_hash), label=f"content of lead #{l.id}",
                                    reason=reason, block_ingestion=True, created_by=user.id if user else None))
    db.flush()
    return entry, len(leads)


class SuppressionIn(BaseModel):
    kind: str
    value: str = Field(min_length=2, max_length=300)
    reason: str = "Opt-out"


@router.get("/suppression")
def list_suppression(user: User = Depends(tenant_user("suppression.view")), db: Session = Depends(get_db)):
    rows = db.scalars(select(SuppressionEntry).where(or_(SuppressionEntry.tenant_id == user.tenant_id,
                                                         SuppressionEntry.tenant_id.is_(None)))
                      .order_by(SuppressionEntry.id.desc())).all()
    return {"entries": [sup_dict(s) for s in rows]}


@router.post("/suppression")
def add_suppression(body: SuppressionIn, user: User = Depends(tenant_user("suppression.edit")),
                    db: Session = Depends(get_db)):
    if body.kind not in KINDS:
        raise HTTPException(400, "Invalid identifier kind")
    entry, n = apply_suppression(db, user.tenant_id, body.kind, body.value, body.reason, False, user)
    audit(db, user, "compliance", "suppression.added", "suppression", entry.id,
          {"kind": body.kind, "label": entry.label, "leads_suppressed": n})
    db.commit()
    return {"entry": sup_dict(entry), "leads_suppressed": n}


@router.delete("/suppression/{eid}")
def remove_suppression(eid: int, user: User = Depends(tenant_user("suppression.edit")), db: Session = Depends(get_db)):
    e = db.get(SuppressionEntry, eid)
    if not e or e.tenant_id != user.tenant_id:
        raise HTTPException(404, "Entry not found")
    if e.block_ingestion:
        raise HTTPException(409, "Entries created by deletion requests cannot be removed")
    audit(db, user, "compliance", "suppression.removed", "suppression", e.id, {"label": e.label})
    db.delete(e)
    db.commit()
    return {"deleted": eid}


# --------------------------------------------------------------- data subject requests

def dsr_dict(r: DataSubjectRequest) -> dict:
    return {"id": r.id, "request_type": r.request_type, "requester_name": r.requester_name,
            "identifier_kind": r.identifier_kind, "identifier_label": r.identifier_label, "details": r.details,
            "status": r.status, "resolution": r.resolution, "affected_leads": r.affected_leads,
            "created_at": iso(r.created_at), "closed_at": iso(r.closed_at)}


class DSRIn(BaseModel):
    request_type: str
    requester_name: str = ""
    identifier_kind: str
    identifier: str = Field(min_length=2, max_length=300)
    details: str = ""


class DSRProcessIn(BaseModel):
    action: str  # complete | reject | in_progress
    resolution: str = ""
    correction: dict | None = None


@router.get("/requests")
def list_requests(user: User = Depends(tenant_user("compliance.view")), db: Session = Depends(get_db)):
    rows = db.scalars(select(DataSubjectRequest).where(or_(DataSubjectRequest.tenant_id == user.tenant_id,
                                                           DataSubjectRequest.tenant_id.is_(None)))
                      .order_by(DataSubjectRequest.id.desc())).all()
    return {"requests": [dsr_dict(r) for r in rows]}


@router.post("/requests")
def create_request(body: DSRIn, user: User = Depends(tenant_user("compliance.manage")), db: Session = Depends(get_db)):
    if body.request_type not in ("access", "correction", "deletion", "complaint", "opt_out") or body.identifier_kind not in KINDS:
        raise HTTPException(400, "Invalid request")
    r = DataSubjectRequest(tenant_id=user.tenant_id, request_type=body.request_type, requester_name=body.requester_name,
                           identifier_kind=body.identifier_kind, identifier_enc=encrypt(body.identifier),
                           identifier_label=mask(body.identifier_kind, body.identifier), details=body.details)
    db.add(r)
    db.flush()
    audit(db, user, "compliance", "dsr.created", "dsr", r.id, {"type": r.request_type})
    db.commit()
    return dsr_dict(r)


@router.post("/requests/{rid}/process")
def process_request(rid: int, body: DSRProcessIn, user: User = Depends(tenant_user("compliance.manage")),
                    db: Session = Depends(get_db)):
    r = db.get(DataSubjectRequest, rid)
    if not r or (r.tenant_id not in (None, user.tenant_id)):
        raise HTTPException(404, "Request not found")
    if r.status in ("completed", "rejected"):
        raise HTTPException(409, "Request already closed")
    ident = decrypt(r.identifier_enc) or ""
    tenant_scope = user.tenant_id
    result: dict = {}
    if body.action == "in_progress":
        r.status = "in_progress"
    elif body.action == "reject":
        r.status, r.closed_at = "rejected", utcnow()
    elif body.action == "complete":
        leads = _matching_leads(db, tenant_scope, r.identifier_kind, ident)
        if r.request_type == "access":
            result["records"] = [{"lead_id": l.id, "evidence": l.evidence, "source_ref": l.source_ref,
                                  "retrieved_at": iso(l.retrieved_at), "status": l.workflow_status} for l in leads]
        elif r.request_type == "correction" and body.correction:
            for l in leads:
                for k in ("locality", "city", "budget", "timeline"):
                    if k in body.correction:
                        setattr(l, k, body.correction[k] or None)
        elif r.request_type in ("opt_out", "deletion"):
            entry, _ = apply_suppression(db, tenant_scope, r.identifier_kind, ident,
                                         f"{r.request_type} request #{r.id}", r.request_type == "deletion", user)
            if r.request_type == "deletion":
                for l in leads:
                    ingestion.deidentify(l, f"[deleted under data-subject request #{r.id}]")
        r.affected_leads = len(leads)
        r.status, r.closed_at = "completed", utcnow()
    else:
        raise HTTPException(400, "Unknown action")
    r.resolution = body.resolution or r.resolution
    r.handled_by = user.id
    audit(db, user, "compliance", f"dsr.{body.action}", "dsr", r.id,
          {"type": r.request_type, "affected_leads": r.affected_leads})
    db.commit()
    return {**dsr_dict(r), **result}


# --------------------------------------------------------------- audit & retention

@router.get("/audit")
def audit_log(category: str | None = None, limit: int = 200, user: User = Depends(require("audit.view", "audit.view.all")),
              db: Session = Depends(get_db)):
    stmt = select(AuditEvent)
    if not has_perm(user, "audit.view.all"):
        stmt = stmt.where(AuditEvent.tenant_id == user.tenant_id)
    if category:
        stmt = stmt.where(AuditEvent.category == category)
    rows = db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(min(limit, 1000))).all()
    return {"events": [{"id": e.id, "tenant_id": e.tenant_id, "user": e.user_email, "category": e.category,
                        "action": e.action, "entity": e.entity, "entity_id": e.entity_id, "details": e.details,
                        "created_at": iso(e.created_at)} for e in rows]}


@router.post("/retention/run")
def run_retention(user: User = Depends(require("compliance.manage", "platform.manage")), db: Session = Depends(get_db)):
    n = ingestion.purge_expired(db)
    audit(db, user, "compliance", "retention.run", None, None, {"deidentified": n})
    db.commit()
    return {"deidentified": n}
