"""Source registry & governance (FR-006, FR-024, section 11.3)."""
from __future__ import annotations

import csv
import hmac
import io
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..models import BusinessProfile, IngestionError, Lead, Source, SourceItem, Tenant, User, utcnow
from ..security import encrypt, get_current_user, has_perm, require, tenant_user
from ..serializers import iso, source_dict
from ..services import connectors, ingestion

router = APIRouter(prefix="/api/sources", tags=["sources"])


def _naive_utc(d: datetime | None) -> datetime | None:
    """Stored datetimes are naive UTC; accept timezone-aware input from clients."""
    if d is not None and d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d
SOURCE_TYPES = ["official_api", "licensed_provider", "public_web", "trend_data", "first_party_form", "licensed_upload"]


class SourceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    source_type: str = ""
    connector: str
    content_kind: str = "signals"  # signals | tenders
    owner_tenant_id: int | None = None  # required for a workspace's own channels (meta_graph)
    secret: str = ""  # write-only credential, stored encrypted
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
    secret: str | None = None  # write-only; "" clears it


class TestIn(BaseModel):
    phrases: list[str] = []


class PermissionIn(BaseModel):
    permission_status: str  # approved | pending | expired | revoked
    legal_review_ref: str = ""
    review_date: datetime | None = None
    note: str = ""


@router.get("")
def list_sources(user: User = Depends(require("sources.view")), db: Session = Depends(get_db)):
    out = []
    for s in db.scalars(select(Source).order_by(Source.id)).all():
        if s.owner_tenant_id is not None and user.tenant_id is not None and s.owner_tenant_id != user.tenant_id:
            continue  # another workspace's own channel
        ingestion.refresh_source_state(db, s)
        d = source_dict(s, include_config=has_perm(user, "sources.manage"))
        out.append(d)
    db.commit()
    return {"sources": out, "types": SOURCE_TYPES}


@router.get("/connectors")
def connector_catalogue(user: User = Depends(require("sources.view"))):
    return {"connectors": [connectors.spec_dict(s) for s in connectors.REGISTRY.values()]}


def _validate_config(connector: str, config: dict) -> dict:
    spec = connectors.REGISTRY[connector]
    clean = dict(config or {})
    for f in spec.config_fields:
        v = clean.get(f["key"])
        if f["kind"] == "list" and isinstance(v, str):
            v = [x.strip() for x in v.replace(",", "\n").splitlines() if x.strip()]
        if f["kind"] == "json" and isinstance(v, str):
            if v.strip():
                try:
                    v = json.loads(v)
                except ValueError:
                    raise HTTPException(400, f"{f['label']}: not valid JSON")
            else:
                v = None
        if f["kind"] == "number" and v not in (None, ""):
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise HTTPException(400, f"{f['label']}: must be a number")
        if v in (None, "", []):
            clean.pop(f["key"], None)
            if f["required"]:
                raise HTTPException(400, f"{f['label']} is required for {spec.label}")
        else:
            clean[f["key"]] = v
    for u in ([clean.get("url")] if clean.get("url") else []) + list(clean.get("urls") or []):
        if not str(u).startswith(("https://", "http://")):
            raise HTTPException(400, f"Not a web URL: {u}")
    return clean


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
    if body.connector not in connectors.CREATABLE:
        raise HTTPException(400, "Invalid connector")
    spec = connectors.REGISTRY[body.connector]
    data = body.model_dump(exclude={"secret"})
    data["source_type"] = body.source_type or spec.source_type
    if data["source_type"] not in SOURCE_TYPES:
        raise HTTPException(400, "Invalid source type")
    data["config"] = _validate_config(body.connector, body.config)
    data["review_date"] = _naive_utc(data.get("review_date"))
    if body.connector == "meta_graph":
        if not body.owner_tenant_id or not db.get(Tenant, body.owner_tenant_id):
            raise HTTPException(400, "Choose the workspace that owns this Facebook Page / Instagram account")
    if body.content_kind not in ("signals", "tenders"):
        raise HTTPException(400, "content_kind must be 'signals' or 'tenders'")
    if body.content_kind == "tenders" and body.connector not in ("rss", "json_api", "webhook"):
        raise HTTPException(400, "Tender sources use the RSS, JSON API or webhook connector")
    # New sources always start pending - collection requires an explicit approval (legal/platform review).
    s = Source(**data, permission_status="pending", health_status="blocked",
               secret_enc=encrypt(body.secret.strip()) if body.secret.strip() else None)
    db.add(s)
    db.flush()
    audit(db, user, "config", "source.created", "source", s.id,
          {"name": s.name, "type": s.source_type, "connector": s.connector, "credential_set": bool(s.secret_enc)})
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
    secret = ch.pop("secret", None)
    if "review_date" in ch:
        ch["review_date"] = _naive_utc(ch["review_date"])
    if "config" in ch and s.connector in connectors.REGISTRY:
        keep = {k: v for k, v in (s.config or {}).items() if k in ("corpus", "anchor")}
        ch["config"] = {**keep, **_validate_config(s.connector, ch["config"])}
    for k, v in ch.items():
        setattr(s, k, v)
    detail = {k: str(v) for k, v in ch.items()}
    if secret is not None:
        s.secret_enc = encrypt(secret.strip()) if secret.strip() else None
        detail["credential"] = "updated" if s.secret_enc else "cleared"
    audit(db, user, "config", "source.updated", "source", s.id, detail)
    db.commit()
    return source_dict(s, True)


@router.post("/{sid}/test")
def test_connection(sid: int, body: TestIn, user: User = Depends(require("sources.manage", "sources.review")),
                    db: Session = Depends(get_db)):
    """Dry run: call the source once and preview a few items. Nothing is stored and no leads are created.

    Allowed before approval so reviewers can check what a source returns, but never for a
    revoked or disabled source.
    """
    s = _get(db, sid)
    if s.owner_tenant_id is not None and user.tenant_id is not None and s.owner_tenant_id != user.tenant_id:
        raise HTTPException(404, "Source not found")
    if s.connector not in connectors.CONNECTORS:
        raise HTTPException(400, "This source is push-only - there is nothing to fetch")
    if not s.enabled or s.permission_status == "revoked":
        raise HTTPException(409, "Source is disabled or its permission was revoked")
    phrases = body.phrases
    if not phrases and user.tenant_id:
        phrases, _ = ingestion.tenant_keywords(db, user.tenant_id)
    ctx = connectors.FetchContext(src=s, since=utcnow() - timedelta(days=7), phrases=phrases, db=db, dry_run=True)
    result: dict = {"ok": False}
    try:
        items = ingestion.fetch_with_retry(ctx, attempts=1)
        result = {"ok": True, "fetched": len(items), "requests": ctx.requests_made, "notes": ctx.notes,
                  "sample": [{"ref": i.ref, "text": i.text[:280], "published_at": iso(i.published_at), "url": i.url,
                              "signal_type": i.signal_type} for i in items[:5]]}
    except connectors.SourceBlocked as exc:
        result = {"ok": False, "blocked": True, "error": str(exc), "requests": ctx.requests_made}
    except Exception as exc:  # network / parsing errors are reported, not raised
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400], "requests": ctx.requests_made}
    audit(db, user, "config", "source.tested", "source", s.id,
          {"ok": result["ok"], "fetched": result.get("fetched", 0), "error": result.get("error", "")})
    db.commit()
    return result


@router.post("/{sid}/webhook")
async def webhook(sid: int, request: Request, db: Session = Depends(get_db)):
    """Signed push endpoint for licensed providers.

    Header `X-LeadIntel-Signature: sha256=<hex HMAC-SHA256 of the raw body with the source's signing secret>`.
    Body: {"items": [{"ref", "text", "published_at", "url", "author_ref", "signal_type"}]} (max 500 items).
    """
    s = db.get(Source, sid)
    if not s or s.connector != "webhook" or not s.secret_enc:
        raise HTTPException(404, "Not found")
    raw = await request.body()
    from ..security import decrypt
    expected = connectors.sign_webhook(decrypt(s.secret_enc) or "", raw)
    if not hmac.compare_digest(expected, request.headers.get("x-leadintel-signature", "")):
        raise HTTPException(401, "Invalid signature")
    now = utcnow()
    ingestion.refresh_source_state(db, s, now)
    ok, reason = ingestion.source_eligibility(s, now)
    if not ok:
        db.commit()
        raise HTTPException(409, reason)
    try:
        rows = json.loads(raw).get("items", [])
    except (ValueError, AttributeError):
        raise HTTPException(400, "Body must be JSON with an 'items' list")
    if not isinstance(rows, list) or len(rows) > 500:
        raise HTTPException(400, "'items' must be a list of at most 500 items")
    counts = {"accepted": 0, "duplicate": 0, "invalid": 0, "over_quota": 0}
    for r in rows:
        ref, text = str((r or {}).get("ref") or "").strip(), str((r or {}).get("text") or "").strip()
        if not ref or not text:
            counts["invalid"] += 1
            continue
        if s.quota_used_today >= s.quota_daily:
            counts["over_quota"] += 1
            continue
        if db.scalar(select(SourceItem.id).where(SourceItem.source_id == s.id, SourceItem.ref == ref[:300])):
            counts["duplicate"] += 1
            continue
        db.add(SourceItem(source_id=s.id, ref=ref[:300], text=text[:4000],
                          published_at=connectors.parse_time(r.get("published_at")),
                          url=(str(r["url"])[:1000] if r.get("url") else None),
                          author_ref=(str(r["author_ref"])[:300] if r.get("author_ref") else None),
                          signal_type=str(r.get("signal_type") or "post")[:30], received_at=now,
                          extra={k: v for k, v in r.items() if k not in
                                 ("ref", "text", "published_at", "url", "author_ref", "signal_type")} or None))
        db.flush()
        s.quota_used_today += 1
        counts["accepted"] += 1
    s.last_success_at = now
    db.commit()
    return counts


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
        s.review_date = _naive_utc(body.review_date)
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
