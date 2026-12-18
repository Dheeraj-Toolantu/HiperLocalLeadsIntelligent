"""FR-003 / FR-004: AI keyword generation and keyword controls."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import BusinessProfile, Keyword, User
from ..security import tenant_user
from ..services import keywords as kwsvc

router = APIRouter(prefix="/api/keywords", tags=["keywords"])
KINDS = {"intent", "synonym", "question", "negative"}
STATUSES = {"suggested", "accepted", "rejected"}


def kw_dict(k: Keyword) -> dict:
    return {"id": k.id, "phrase": k.phrase, "kind": k.kind, "group": k.group, "status": k.status, "origin": k.origin}


class GenerateIn(BaseModel):
    description: str = ""
    offerings: list[str] = []
    city: str | None = None


class KeywordIn(BaseModel):
    phrase: str = Field(min_length=2, max_length=200)
    kind: str = "intent"
    group: str = "General"
    status: str = "accepted"


class KeywordPatch(BaseModel):
    phrase: str | None = None
    kind: str | None = None
    group: str | None = None
    status: str | None = None


class BulkIn(BaseModel):
    ids: list[int]
    status: str


@router.get("")
def list_keywords(user: User = Depends(tenant_user()), db: Session = Depends(get_db)):
    ks = db.scalars(select(Keyword).where(Keyword.tenant_id == user.tenant_id).order_by(Keyword.group, Keyword.id)).all()
    return {"keywords": [kw_dict(k) for k in ks]}


@router.post("/generate")
def generate(body: GenerateIn, user: User = Depends(tenant_user("keywords.edit")), db: Session = Depends(get_db)):
    p = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == user.tenant_id))
    desc = body.description or p.description
    offerings = body.offerings or p.offerings
    city = body.city or next((a.get("city") for a in p.service_areas if a.get("city")), None)
    res = kwsvc.generate(desc, offerings, p.industry, city)
    existing = {k.phrase.lower() for k in db.scalars(select(Keyword).where(Keyword.tenant_id == user.tenant_id)).all()}
    created = []
    for s in res["suggestions"]:
        if s["phrase"].lower() in existing or s["kind"] not in KINDS:
            continue
        k = Keyword(tenant_id=user.tenant_id, phrase=s["phrase"], kind=s["kind"], group=s.get("group") or "General",
                    status="suggested", origin="ai")
        db.add(k)
        existing.add(s["phrase"].lower())
        created.append(k)
    db.flush()
    audit(db, user, "config", "keywords.generated", "keyword", None, {"provider": res["provider"], "count": len(created)})
    db.commit()
    return {"provider": res["provider"], "created": [kw_dict(k) for k in created]}


@router.post("")
def add_keyword(body: KeywordIn, user: User = Depends(tenant_user("keywords.edit")), db: Session = Depends(get_db)):
    if body.kind not in KINDS or body.status not in STATUSES:
        raise HTTPException(400, "Invalid kind/status")
    k = Keyword(tenant_id=user.tenant_id, phrase=body.phrase.strip().lower(), kind=body.kind, group=body.group,
                status=body.status, origin="user")
    db.add(k)
    db.flush()
    audit(db, user, "config", "keyword.added", "keyword", k.id, {"phrase": k.phrase, "kind": k.kind})
    db.commit()
    return kw_dict(k)


def _get(db: Session, user: User, kid: int) -> Keyword:
    k = db.get(Keyword, kid)
    if not k or k.tenant_id != user.tenant_id:
        raise HTTPException(404, "Keyword not found")
    return k


@router.patch("/{kid}")
def patch_keyword(kid: int, body: KeywordPatch, user: User = Depends(tenant_user("keywords.edit")),
                  db: Session = Depends(get_db)):
    k = _get(db, user, kid)
    changes = body.model_dump(exclude_none=True)
    if "kind" in changes and changes["kind"] not in KINDS or "status" in changes and changes["status"] not in STATUSES:
        raise HTTPException(400, "Invalid kind/status")
    for f, v in changes.items():
        setattr(k, f, v.strip().lower() if f == "phrase" else v)
    audit(db, user, "config", "keyword.updated", "keyword", k.id, changes)
    db.commit()
    return kw_dict(k)


@router.post("/bulk")
def bulk(body: BulkIn, user: User = Depends(tenant_user("keywords.edit")), db: Session = Depends(get_db)):
    if body.status not in STATUSES:
        raise HTTPException(400, "Invalid status")
    n = 0
    for kid in body.ids:
        k = db.get(Keyword, kid)
        if k and k.tenant_id == user.tenant_id:
            k.status = body.status
            n += 1
    audit(db, user, "config", "keywords.bulk_status", "keyword", None, {"status": body.status, "count": n})
    db.commit()
    return {"updated": n}


@router.delete("/{kid}")
def delete_keyword(kid: int, user: User = Depends(tenant_user("keywords.edit")), db: Session = Depends(get_db)):
    k = _get(db, user, kid)
    audit(db, user, "config", "keyword.deleted", "keyword", k.id, {"phrase": k.phrase})
    db.delete(k)
    db.commit()
    return {"deleted": kid}
