"""Governed ingestion pipeline (FR-006, FR-007, FR-015, FR-021, FR-024, section 7 steps 5-8).

* Ingests only from registry sources that are enabled, approved and within
  their review date; anything else is skipped and the reason is recorded.
* Respects per-source daily quotas - when a limit is hit, collection stops.
  There is no retry-around, proxy rotation or any other evasion behaviour.
* Idempotent: the same source item is never stored twice for a search.
* Retries transient connector failures with exponential backoff; final
  failures go to a dead-letter table and show up in source health.
"""
from __future__ import annotations

import hashlib
import re
import time
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..data import demo_corpus
from ..models import (
    BusinessProfile, IngestionError, Keyword, Lead, LeadSearchMatch, SavedSearch, SearchRun, Source, SuppressionEntry, Tenant, utcnow,
)
from ..security import encrypt, identifier_hash
from . import ai_provider, extraction, location, scoring


@dataclass
class SignalItem:
    ref: str
    text: str
    published_at: datetime | None
    url: str | None = None
    author_ref: str | None = None
    signal_type: str = "post"
    business_contact: dict | None = None
    volunteered_contact: dict | None = None
    consent: dict | None = None
    extra: dict = field(default_factory=dict)


class SourceBlocked(Exception):
    pass


# ---------------------------------------------------------------- governance

def source_eligibility(src: Source, now: datetime | None = None) -> tuple[bool, str]:
    now = now or utcnow()
    if not src.enabled:
        return False, "Source disabled (kill switch)"
    if src.permission_status == "revoked":
        return False, "Access permission revoked - collection stopped"
    if src.permission_status == "expired" or (src.review_date and src.review_date < now):
        return False, "Permission review date passed - collection paused until re-approved"
    if src.permission_status != "approved":
        return False, f"Permission status '{src.permission_status}' - not approved for collection"
    if src.health_status == "paused":
        return False, "Source paused by administrator"
    return True, "ok"


def refresh_source_state(db: Session, src: Source, now: datetime | None = None) -> None:
    now = now or utcnow()
    if src.review_date and src.review_date < now and src.permission_status == "approved":
        src.permission_status = "expired"
    ok, _ = source_eligibility(src, now)
    if not ok and src.health_status not in ("paused",):
        src.health_status = "blocked"
    elif ok and src.health_status == "blocked":
        src.health_status = "active"
    today = now.strftime("%Y-%m-%d")
    if src.quota_reset_on != today:
        src.quota_reset_on = today
        src.quota_used_today = 0


# ---------------------------------------------------------------- connectors

def _fetch_demo(src: Source, since: datetime) -> list[SignalItem]:
    corpus, base = demo_corpus.CORPORA[src.config["corpus"]]
    anchor = datetime.fromisoformat(src.config["anchor"])
    items = []
    for ref, hours, stype, author, text in corpus:
        pub = anchor - timedelta(hours=hours)
        if pub < since:
            continue
        items.append(SignalItem(ref=ref, text=text, published_at=pub, url=base + ref, author_ref=author, signal_type=stype))
    return items


def _robots_allows(url: str) -> bool:
    parts = urlparse(url)
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = httpx.get(f"{parts.scheme}://{parts.netloc}/robots.txt", timeout=10)
        if r.status_code >= 400:
            return True
        rp.parse(r.text.splitlines())
        return rp.can_fetch("LeadIntelBot", url)
    except httpx.HTTPError:
        return False


def _fetch_rss(src: Source, since: datetime) -> list[SignalItem]:
    url = src.config.get("url", "")
    if not url:
        raise SourceBlocked("No feed URL configured")
    if not _robots_allows(url):
        raise SourceBlocked("robots.txt disallows collection - not bypassed")
    r = httpx.get(url, timeout=15, headers={"User-Agent": "LeadIntelBot/1.0 (+governed collection)"})
    if r.status_code in (401, 403, 429):
        raise SourceBlocked(f"Access restricted by source (HTTP {r.status_code}) - collection paused, not bypassed")
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "").strip()
        link = it.findtext("link")
        guid = it.findtext("guid") or link or title
        items.append(SignalItem(ref=guid[:290], text=(title + ". " + desc).strip(". "), published_at=None, url=link))
    return items


CONNECTORS = {"demo_corpus": _fetch_demo, "rss": _fetch_rss}


def fetch_with_retry(src: Source, since: datetime, attempts: int = 3) -> list[SignalItem]:
    fn = CONNECTORS.get(src.connector)
    if fn is None:
        raise SourceBlocked(f"Connector '{src.connector}' is push-only (not searchable)")
    delay = 0.2
    for i in range(attempts):
        try:
            return fn(src, since)
        except SourceBlocked:
            raise
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(delay)
            delay *= 2
    return []


# ---------------------------------------------------------------- helpers

def content_hash(text: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return hashlib.sha256(norm.encode()).hexdigest()


def _shingles(text: str) -> set[str]:
    w = re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()
    return {" ".join(w[i:i + 3]) for i in range(max(1, len(w) - 2))}


def jaccard(a: str, b: str) -> float:
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / max(1, len(sa | sb))


def suppression_hashes(item: SignalItem) -> list[str]:
    hs = [identifier_hash("content", content_hash(item.text))]
    if item.author_ref:
        hs.append(identifier_hash("author_ref", item.author_ref))
    if item.url:
        hs.append(identifier_hash("source_url", item.url))
    vc = item.volunteered_contact or {}
    if vc.get("email"):
        hs.append(identifier_hash("email", vc["email"]))
    if vc.get("phone"):
        hs.append(identifier_hash("phone", vc["phone"]))
    return hs


def tenant_keywords(db: Session, tenant_id: int) -> tuple[list[str], list[str]]:
    kws = db.scalars(select(Keyword).where(Keyword.tenant_id == tenant_id, Keyword.status == "accepted")).all()
    return [k.phrase for k in kws if k.kind != "negative"], [k.phrase for k in kws if k.kind == "negative"]


# ---------------------------------------------------------------- pipeline

def process_item(db: Session, tenant: Tenant, src: Source, item: SignalItem, search: SavedSearch | None,
                 include: list[str], negative: list[str], offerings: list[str], now: datetime,
                 always_relevant: bool = False) -> tuple[str, Lead | None]:
    # Suppression / deletion requests: never re-ingest deleted records
    hashes = suppression_hashes(item)
    sup = db.scalars(select(SuppressionEntry).where(
        SuppressionEntry.value_hash.in_(hashes),
        or_(SuppressionEntry.tenant_id == tenant.id, SuppressionEntry.tenant_id.is_(None)))).all()
    if any(s.block_ingestion for s in sup):
        return "blocked_by_deletion_request", None

    search_id = search.id if search else None
    exists = db.scalar(select(Lead).where(Lead.tenant_id == tenant.id, Lead.source_id == src.id,
                                          Lead.source_ref == item.ref))
    if exists:
        # Idempotent: the signal is stored once; link it to this search if it matches.
        if search_id and not db.scalar(select(LeadSearchMatch.id).where(LeadSearchMatch.lead_id == exists.id,
                                                                       LeadSearchMatch.search_id == search_id)):
            matched_kw, neg_kw = extraction.match_keywords(item.text, include, negative)
            if (matched_kw or always_relevant) and not neg_kw and not exists.deidentified and not (
                    search.city and exists.city and exists.city.lower() != search.city.lower()):
                db.add(LeadSearchMatch(lead_id=exists.id, search_id=search_id, matched_at=now))
                return "linked_existing", exists
        return "already_ingested", None

    matched, neg = extraction.match_keywords(item.text, include, negative)
    if neg:
        return "excluded_negative_keyword", None
    if not matched and not always_relevant:
        return "not_relevant", None

    ex = extraction.classify_and_extract(item.text, item.signal_type, offerings, matched)
    if ex["promotional"]:
        return "excluded_promotional", None
    ex = ai_provider.validated_refinement(item.text, ex)
    loc = location.extract_locations(item.text)
    if item.signal_type == "enquiry" and loc["location_type"] == "mentioned" and loc["locality"]:
        # Location field of a first-party enquiry form is, by design, the service location.
        loc["location_type"], loc["location_confidence"] = "service", "high"
        loc["location_provenance"] += " Stated in the enquiry form's location field (service location)."

    if search and search.city and loc["city"] and loc["city"].lower() != search.city.lower():
        return "outside_geography", None

    # Permitted-fields governance: store only what the source registry allows
    permitted = set(src.permitted_fields or [])
    author = item.author_ref if "author_ref" in permitted else None
    url = item.url if "url" in permitted else None

    related = 0
    if author:
        related = db.query(Lead).filter(Lead.tenant_id == tenant.id, Lead.source_id == src.id,
                                        Lead.author_ref == author).count()

    chash = content_hash(item.text)
    dup_of = None
    recent = db.scalars(select(Lead).where(Lead.tenant_id == tenant.id, Lead.is_duplicate.is_(False),
                                           Lead.retrieved_at >= now - timedelta(days=30))).all()
    for other in recent:
        if other.content_hash == chash or (not other.deidentified and jaccard(other.evidence, item.text) >= 0.75):
            dup_of = other.id
            break

    sc = scoring.score_lead(ex, loc, item.published_at, now, related, tenant.scoring_weights)

    lead = Lead(
        tenant_id=tenant.id, search_id=search_id, source_id=src.id, source_ref=item.ref, source_url=url,
        signal_type=item.signal_type, author_ref=author, evidence=item.text[:1000], content_hash=chash,
        source_published_at=item.published_at, retrieved_at=now,
        intent_category=ex["intent_category"], intent_confidence=ex["intent_confidence"],
        intent_signals=ex["intent_signals"], requirement_summary=extraction.summarise(ex, loc),
        product_service=ex["product_service"], requirement_details=ex["requirement_details"],
        budget=ex["budget"], timeline=ex["timeline"], extraction=ex["extraction"], matched_keywords=matched,
        country=loc["country"], state=loc["state"], city=loc["city"], locality=loc["locality"],
        location_type=loc["location_type"], location_confidence=loc["location_confidence"],
        location_provenance=loc["location_provenance"], location_evidence=loc["location_evidence"],
        other_locations=loc["other_locations"], pin=loc["pin"], pin_status=loc["pin_status"], pin_raw=loc["pin_raw"],
        pin_provenance=loc["pin_provenance"], lat=loc["lat"], lng=loc["lng"], coords_reliable=loc["coords_reliable"],
        score=sc["score"], score_label=sc["score_label"], confidence=sc["confidence"],
        score_factors=sc["score_factors"], score_explanation=sc["score_explanation"],
        scoring_version=sc["scoring_version"], model_version=ex.get("model_version", settings.extractor_version),
        needs_human_review=sc["needs_human_review"], review_reasons=sc["review_reasons"],
        is_duplicate=dup_of is not None, duplicate_of=dup_of, related_count=related,
        review_outcome="needs_review" if sc["needs_human_review"] else "none",
        business_contact=item.business_contact,
        volunteered_contact_enc=encrypt(_contact_str(item.volunteered_contact)) if item.volunteered_contact else None,
        consent_status="granted" if item.consent and item.consent.get("granted") else "none",
        consent=item.consent, suppressed=bool(sup),
    )
    if dup_of:
        lead.review_reasons = sorted(set(lead.review_reasons + ["Likely duplicate"]))
    db.add(lead)
    db.flush()
    if search_id:
        db.add(LeadSearchMatch(lead_id=lead.id, search_id=search_id, matched_at=now))
    return ("duplicate" if dup_of else "stored"), lead


def _contact_str(c: dict) -> str:
    import json
    return json.dumps({k: v for k, v in c.items() if v})


def run_search(db: Session, search: SavedSearch, trigger: str = "manual") -> SearchRun:
    t0 = time.time()
    now = utcnow()
    tenant = db.get(Tenant, search.tenant_id)
    run = SearchRun(tenant_id=tenant.id, search_id=search.id, trigger=trigger, started_at=now)
    db.add(run)
    db.flush()
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == tenant.id))
    offerings = profile.offerings if profile else []
    acc_inc, acc_neg = tenant_keywords(db, tenant.id)
    include = search.include_phrases or acc_inc
    negative = sorted(set((search.negative_phrases or []) + acc_neg))
    since = now - timedelta(days=search.date_range_days or 7)

    stats: dict[str, int] = {}
    source_results = []
    for sid in search.source_ids or []:
        src = db.get(Source, sid)
        if src is None:
            continue
        refresh_source_state(db, src, now)
        ok, reason = source_eligibility(src, now)
        if not ok:
            source_results.append({"source_id": src.id, "source": src.name, "status": "skipped", "reason": reason})
            continue
        if src.connector not in CONNECTORS:
            source_results.append({"source_id": src.id, "source": src.name, "status": "skipped",
                                   "reason": "Push-only source (enquiry form / licensed upload) - records arrive on submission"})
            continue
        try:
            items = fetch_with_retry(src, since)
        except SourceBlocked as exc:
            src.health_status = "blocked"
            src.last_error, src.last_error_at = str(exc), now
            src.error_count += 1
            db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, run_id=run.id, error=str(exc)))
            source_results.append({"source_id": src.id, "source": src.name, "status": "blocked", "reason": str(exc)})
            continue
        except Exception as exc:
            src.health_status = "error"
            src.last_error, src.last_error_at = f"{type(exc).__name__}: {exc}"[:500], now
            src.error_count += 1
            db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, run_id=run.id, error=src.last_error, attempts=3))
            source_results.append({"source_id": src.id, "source": src.name, "status": "error", "reason": src.last_error})
            continue

        counts: dict[str, int] = {}
        quota_hit = False
        for item in items:
            if src.quota_used_today >= src.quota_daily:
                quota_hit = True
                break
            src.quota_used_today += 1
            try:
                outcome, _ = process_item(db, tenant, src, item, search, include, negative, offerings, now)
            except Exception as exc:  # dead-letter the item, keep going
                db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, run_id=run.id, item_ref=item.ref,
                                      error=f"{type(exc).__name__}: {exc}"[:500]))
                outcome = "error"
            counts[outcome] = counts.get(outcome, 0) + 1
            stats[outcome] = stats.get(outcome, 0) + 1
        stats["fetched"] = stats.get("fetched", 0) + len(items)
        src.last_success_at = now
        if src.health_status in ("error",):
            src.health_status = "active"
        status = "quota_limited" if quota_hit else "ok"
        source_results.append({"source_id": src.id, "source": src.name, "status": status, "fetched": len(items),
                               "outcomes": counts,
                               "reason": "Daily quota reached - remaining items not collected" if quota_hit else ""})

    run.stats = stats
    run.source_results = source_results
    run.finished_at = utcnow()
    run.status = "completed"
    run.duration_ms = int((time.time() - t0) * 1000)
    search.last_run_at = now
    if search.schedule_hours:
        search.next_run_at = now + timedelta(hours=search.schedule_hours)
    db.flush()
    return run


def ingest_enquiry(db: Session, tenant: Tenant, src: Source, data: dict) -> Lead | None:
    """First-party enquiry form: voluntarily submitted information with notice and consent."""
    now = utcnow()
    ok, reason = source_eligibility(src, now)
    if not ok:
        raise SourceBlocked(reason)
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == tenant.id))
    include, negative = tenant_keywords(db, tenant.id)
    text = data["requirement"].strip()
    if data.get("locality"):
        text += f" Location: {data['locality']}" + (f", {data['city']}" if data.get("city") else "") + "."
    if data.get("pin"):
        text += f" PIN {data['pin']}."
    if data.get("budget"):
        text += f" Budget {data['budget']}."
    if data.get("timeline"):
        text += f" Needed {data['timeline']}."
    consent = None
    if data.get("consent"):
        consent = {"granted": True, "source": "first-party enquiry form", "timestamp": now.isoformat() + "Z",
                   "purpose": data.get("consent_purpose") or "Respond to this enquiry", "channel": data.get("consent_channel") or "email",
                   "notice_version": "enquiry-notice-v1"}
    item = SignalItem(ref=f"enq-{int(now.timestamp() * 1000)}", text=text, published_at=now, signal_type="enquiry",
                      volunteered_contact={"name": data.get("name"), "email": data.get("email"), "phone": data.get("phone")},
                      consent=consent)
    _, lead = process_item(db, tenant, src, item, None, include, [], profile.offerings if profile else [], now,
                           always_relevant=True)
    return lead


def purge_expired(db: Session) -> int:
    """Retention (NFR): de-identify leads older than their source's retention period."""
    now = utcnow()
    n = 0
    for src in db.scalars(select(Source)).all():
        cutoff = now - timedelta(days=src.retention_days)
        for lead in db.scalars(select(Lead).where(Lead.source_id == src.id, Lead.retrieved_at < cutoff,
                                                  Lead.deidentified.is_(False))).all():
            deidentify(lead, "[removed under retention policy]")
            n += 1
    return n


def deidentify(lead: Lead, marker: str) -> None:
    lead.evidence = marker
    lead.author_ref = None
    lead.source_url = None
    lead.volunteered_contact_enc = None
    lead.business_contact = None
    lead.location_evidence = None
    lead.extraction = {}
    lead.intent_signals = []
    lead.deidentified = True
    lead.suppressed = True
