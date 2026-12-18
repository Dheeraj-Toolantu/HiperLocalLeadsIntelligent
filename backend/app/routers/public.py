"""Public, unauthenticated endpoints: first-party enquiry form (voluntary, with notice
and consent) and an opt-out / data-request form for members of the public."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import BusinessProfile, DataSubjectRequest, Source, Tenant
from ..security import encrypt, mask
from ..services import ingestion

router = APIRouter(prefix="/api/public", tags=["public"])

NOTICE = ("{company} will use the details you submit only to respond to this enquiry through the channel you choose. "
          "Your details are not sold or shared for unrelated marketing. You can withdraw consent or request access, "
          "correction or deletion at any time using the opt-out page.")


def _tenant(db: Session, slug: str) -> Tenant:
    t = db.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.status == "active"))
    if not t:
        raise HTTPException(404, "Business not found")
    return t


def _form_source(db: Session) -> Source:
    s = db.scalar(select(Source).where(Source.connector == "enquiry_form"))
    if not s:
        raise HTTPException(503, "Enquiry form source not configured")
    return s


@router.get("/enquiry/{slug}")
def enquiry_form(slug: str, db: Session = Depends(get_db)):
    t = _tenant(db, slug)
    p = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == t.id))
    return {"company": p.company_name, "offerings": p.offerings, "notice": NOTICE.format(company=p.company_name),
            "notice_version": "enquiry-notice-v1"}


class EnquiryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(None, max_length=20)
    requirement: str = Field(min_length=10, max_length=2000)
    city: str | None = None
    locality: str | None = None
    pin: str | None = None
    budget: str | None = None
    timeline: str | None = None
    consent: bool = False
    consent_channel: str = "email"
    website: str | None = None  # honeypot - must stay empty


@router.post("/enquiry/{slug}")
def submit_enquiry(slug: str, body: EnquiryIn, db: Session = Depends(get_db)):
    if body.website:
        raise HTTPException(400, "Invalid submission")
    if not body.email and not body.phone:
        raise HTTPException(400, "Provide an email or phone number so the business can respond")
    t = _tenant(db, slug)
    src = _form_source(db)
    data = body.model_dump()
    data["consent_purpose"] = "Respond to this enquiry"
    try:
        lead = ingestion.ingest_enquiry(db, t, src, data)
    except ingestion.SourceBlocked as exc:
        raise HTTPException(503, str(exc))
    audit(db, None, "user_action", "enquiry.submitted", "lead", lead.id if lead else None,
          {"consent": body.consent}, tenant_id=t.id)
    db.commit()
    return {"message": "Thank you - your enquiry has been sent to the business."}


class OptOutIn(BaseModel):
    request_type: str = "opt_out"  # opt_out | deletion | access | correction | complaint
    name: str = ""
    identifier_kind: str
    identifier: str = Field(min_length=3, max_length=300)
    details: str = ""


@router.post("/opt-out")
def opt_out(body: OptOutIn, db: Session = Depends(get_db)):
    if body.request_type not in ("opt_out", "deletion", "access", "correction", "complaint"):
        raise HTTPException(400, "Invalid request type")
    if body.identifier_kind not in ("email", "phone", "author_ref", "source_url"):
        raise HTTPException(400, "Invalid identifier type")
    r = DataSubjectRequest(tenant_id=None, request_type=body.request_type, requester_name=body.name,
                           identifier_kind=body.identifier_kind, identifier_enc=encrypt(body.identifier),
                           identifier_label=mask(body.identifier_kind, body.identifier), details=body.details)
    db.add(r)
    db.flush()
    audit(db, None, "compliance", "dsr.public_submitted", "dsr", r.id, {"type": body.request_type}, tenant_id=None)
    db.commit()
    return {"message": "Your request has been recorded and will be handled by our compliance team.", "reference": f"DSR-{r.id}"}
