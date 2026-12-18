"""Tender finder: open public procurement notices that match the workspace's offerings.

Tenders are published by procuring bodies for anyone to bid on, so they carry no
personal data. They still come only from registry sources marked "tenders" that
are approved, within quota and within their review date (the same governance as
demand signals), or from files and entries the team adds itself.

Every extracted field (deadline, value, EMD, reference number, authority,
location) is taken from the notice text or from a structured field the source
supplies. Nothing is guessed: a missing deadline stays unknown and is flagged for
review rather than estimated.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BusinessProfile, IngestionError, Source, Tender, Tenant, utcnow
from ..reference import postal
from . import location
from .connectors import FetchContext, SignalItem, SourceBlocked, parse_time  # noqa: F401 (parse_time re-exported)
from .ingestion import content_hash, fetch_with_retry, refresh_source_state, source_eligibility, tenant_keywords

DEFAULT_PREFS = {"min_value": 500000, "max_value": 50000000, "include_terms": [], "exclude_terms": []}

# Scope vocabulary for interior work. Strong terms describe interior work on their own;
# supporting terms count only alongside a strong term or an accepted keyword.
STRONG_TERMS = ["interior", "interiors", "fit-out", "fitout", "fit out", "furnishing", "furnishings", "turnkey interior",
                "interior design", "modular kitchen", "false ceiling", "modular furniture", "workstations",
                "office refurbishment", "refurbishment", "renovation"]
SUPPORT_TERMS = ["furniture", "gypsum", "partition", "partitions", "flooring", "wardrobe", "wardrobes", "cabins",
                 "acoustic", "panelling", "paneling", "upholstery", "carpentry", "wall finishes", "painting", "pantry",
                 "conference room", "civil and interior"]
EXCLUDE_DEFAULT = ["medical consumables", "surgical", "medicines", "road resurfacing", "storm water", "drainage",
                   "recruitment", "manpower supply", "security services", "vehicle hiring"]

WORK_TYPES = [("Office fit-out", ["workstation", "office", "cabins", "conference"]),
              ("Modular kitchen / pantry", ["kitchen", "pantry", "canteen"]),
              ("Furniture supply", ["supply", "furniture"]),
              ("Renovation", ["renovation", "refurbish"]),
              ("Design consultancy", ["consultant", "empanelment", "design consultancy"]),
              ("Turnkey interiors", ["turnkey", "interior"])]

_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
_DATE = (rf"(\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}|\d{{1,2}}[- ](?:{_MONTHS})[a-z]*[- ,]+\d{{4}}"
         rf"|\d{{4}}-\d{{2}}-\d{{2}})(?:[ ,T]+(\d{{1,2}}:\d{{2}})(?:\s*([ap]m))?)?")
_DEADLINE_RE = re.compile(
    r"(bid\s+(?:submission\s+)?end\s+date|last\s+date(?:\s+(?:of|for))?(?:\s+bid)?\s+submission|last\s+date"
    r"|closing\s+date|due\s+date|submission\s+deadline|bid\s+due\s+date)\s*[:\-]?\s*" + _DATE, re.I)
_AMOUNT = r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lakhs|lac|crore|crores|cr)?"
_VALUE_RE = re.compile(r"(estimated\s+(?:cost|value)|tender\s+value|approx(?:imate)?\s+value|project\s+cost)"
                       r"\s*[:\-]?\s*" + _AMOUNT, re.I)
_EMD_RE = re.compile(r"(emd|earnest\s+money(?:\s+deposit)?)\s*[:\-]?\s*" + _AMOUNT, re.I)
_REF_RE = re.compile(r"\b(tender\s*(?:no|number|id|ref)|nit\s*no|bid\s*(?:no|number)|rfp\s*no|eoi\s*no|reference\s*no)"
                     r"\s*[.:\-]*\s*([A-Z0-9][A-Z0-9/\-_.]{3,60}[A-Z0-9])", re.I)
_AUTH_RE = re.compile(r"\b(authority|organisation|organization|department|buyer|procuring\s+entity)\s*:\s*([^.\n]{3,120})",
                      re.I)


def _amount(num: str, unit: str | None) -> float | None:
    try:
        v = float(num.replace(",", ""))
    except ValueError:
        return None
    unit = (unit or "").lower()
    if unit.startswith(("lakh", "lac")):
        v *= 100_000
    elif unit.startswith(("crore", "cr")):
        v *= 10_000_000
    return v


def fmt_inr(v: float | None) -> str:
    if v is None:
        return ""
    if v >= 10_000_000:
        return f"₹{v / 10_000_000:.2f} crore".replace(".00 ", " ")
    if v >= 100_000:
        return f"₹{v / 100_000:.2f} lakh".replace(".00 ", " ")
    return f"₹{v:,.0f}"


def _parse_date(d: str, t: str | None, ampm: str | None) -> datetime | None:
    d = d.strip().replace(",", " ")
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y", "%Y-%m-%d", "%d %b %Y", "%d-%b-%Y",
                "%d %B %Y", "%d-%B-%Y"):
        try:
            dt = datetime.strptime(re.sub(r"\s+", " ", d), fmt)
            break
        except ValueError:
            continue
    else:
        return None
    if t:
        h, m = (int(x) for x in t.split(":"))
        if ampm and ampm.lower() == "pm" and h < 12:
            h += 12
        dt = dt.replace(hour=h % 24, minute=m)
    else:
        dt = dt.replace(hour=23, minute=59)
    # Indian portals publish IST; store UTC
    return dt - timedelta(hours=5, minutes=30)


def extract(text: str, extra: dict | None = None) -> dict:
    """Pull explicitly stated tender facts out of a notice. Structured `extra` fields win over text."""
    extra = extra or {}
    out: dict = {"deadline": None, "deadline_text": None, "estimated_value": None, "value_text": None,
                 "emd_value": None, "emd_text": None, "reference_no": None, "authority": None}
    m = _DEADLINE_RE.search(text)
    if m:
        out["deadline"] = _parse_date(m.group(2), m.group(3), m.group(4))
        out["deadline_text"] = m.group(0)[:120]
    if extra.get("deadline"):
        out["deadline"] = parse_time(extra["deadline"]) or out["deadline"]
        out["deadline_text"] = f"Deadline field: {extra['deadline']}"[:120]
    m = _VALUE_RE.search(text)
    if m:
        out["estimated_value"], out["value_text"] = _amount(m.group(2), m.group(3)), m.group(0)[:120]
    if extra.get("estimated_value") not in (None, ""):
        try:
            out["estimated_value"] = float(str(extra["estimated_value"]).replace(",", ""))
            out["value_text"] = f"Value field: {extra['estimated_value']}"
        except ValueError:
            pass
    m = _EMD_RE.search(text)
    if m:
        out["emd_value"], out["emd_text"] = _amount(m.group(2), m.group(3)), m.group(0)[:120]
    if extra.get("emd") not in (None, ""):
        try:
            out["emd_value"] = float(str(extra["emd"]).replace(",", ""))
            out["emd_text"] = f"EMD field: {extra['emd']}"
        except ValueError:
            pass
    m = _REF_RE.search(text)
    out["reference_no"] = str(extra.get("reference_no") or (m.group(2) if m else "") or "") or None
    m = _AUTH_RE.search(text)
    out["authority"] = str(extra.get("authority") or (m.group(2).strip() if m else "") or "") or None
    return out


def match_scope(text: str, include: list[str], exclude: list[str]) -> tuple[list[str], list[str], list[str]]:
    low = text.lower()

    def hit(term: str) -> bool:
        return re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"(?![a-z])", low) is not None
    strong = sorted({t for t in STRONG_TERMS + include if t and hit(t)})
    support = sorted({t for t in SUPPORT_TERMS if hit(t)} - set(strong))
    excluded = sorted({t for t in EXCLUDE_DEFAULT + exclude if t and hit(t)})
    return strong, support, excluded


def work_type(text: str) -> str | None:
    low = text.lower()
    for label, terms in WORK_TYPES:
        if all(t in low for t in terms[:1]) and any(t in low for t in terms):
            return label
    return None


def _service_distance(loc: dict, areas: list[dict]) -> tuple[float | None, bool | None]:
    if not loc.get("coords_reliable") or loc.get("lat") is None:
        return None, None
    best, inside = None, False
    for a in areas:
        ref = None
        if a.get("pin"):
            v = postal.validate_pin(a["pin"])
            ref = v["localities"][0] if v["localities"] else None
        if not ref and a.get("locality"):
            found = postal.find_locality(a["locality"], a.get("city"))
            ref = found[0] if found else None
        if not ref:
            continue
        d = location.haversine_km(loc["lat"], loc["lng"], ref["lat"], ref["lng"])
        if best is None or d < best:
            best = d
        if d <= float(a.get("radius_km") or 10):
            inside = True
    return (round(best, 1) if best is not None else None), (inside if best is not None else None)


def status_of(deadline: datetime | None, now: datetime | None = None) -> str:
    now = now or utcnow()
    if deadline is None:
        return "deadline_unknown"
    if deadline < now:
        return "closed"
    if deadline - now <= timedelta(days=7):
        return "closing_soon"
    return "open"


def score(strong: list[str], support: list[str], loc: dict, distance: float | None, inside: bool | None,
          service_cities: set[str], facts: dict, prefs: dict, now: datetime) -> dict:
    factors, reasons = [], []
    # 1. Scope match (35)
    scope = min(35, 25 + 5 * (len(strong) - 1) + 2 * len(support)) if strong else 0
    factors.append({"key": "scope", "label": "Scope matches your services", "max": 35, "points": scope,
                    "detail": ", ".join(strong + support) or "No interior scope terms found"})
    # 2. Location (25)
    city = (loc.get("city") or "").lower()
    if inside:
        pts, det = 25, f"Within your service area ({distance} km from the nearest one)"
    elif city and city in service_cities:
        pts, det = 18, f"In {loc['city']}" + (f", {distance} km from your service area" if distance is not None else "")
    elif city:
        pts, det = 4, f"In {loc['city']}, outside your service cities"
    else:
        pts, det = 6, "Location not found in the notice or not in the reference dataset"
        reasons.append("Location unknown")
    factors.append({"key": "location", "label": "Location", "max": 25, "points": pts, "detail": det})
    # 3. Time to prepare (20)
    dl = facts["deadline"]
    if dl is None:
        pts, det = 6, "No submission deadline stated"
        reasons.append("Deadline not stated - check the notice or corrigenda")
    else:
        days = (dl - now).total_seconds() / 86400
        if days < 0:
            pts, det = 0, "Submission deadline has passed"
        elif days >= 14:
            pts, det = 20, f"{int(days)} days to prepare the bid"
        elif days >= 7:
            pts, det = 14, f"{int(days)} days to prepare the bid"
        elif days >= 3:
            pts, det = 7, f"Only {int(days)} days left"
        else:
            pts, det = 2, f"Closes in {max(0, round(days * 24))} hours"
    factors.append({"key": "time", "label": "Time to prepare", "max": 20, "points": pts, "detail": det})
    # 4. Value fit (20)
    v, lo, hi = facts["estimated_value"], prefs.get("min_value"), prefs.get("max_value")
    if v is None:
        pts, det = 10, "Estimated value not stated"
    elif (lo is None or v >= lo) and (hi is None or v <= hi):
        pts, det = 20, f"{fmt_inr(v)} is within your preferred range"
    elif lo is not None and v < lo:
        pts, det = 8, f"{fmt_inr(v)} is below your minimum ({fmt_inr(lo)})"
    else:
        pts, det = 6, f"{fmt_inr(v)} is above your maximum ({fmt_inr(hi)}) - check turnover and experience criteria"
    factors.append({"key": "value", "label": "Contract value", "max": 20, "points": pts, "detail": det})
    total = int(round(sum(f["points"] for f in factors)))
    label = "Strong fit" if total >= 75 else "Good fit" if total >= 55 else "Possible fit" if total >= 35 else "Weak fit"
    top = sorted(factors, key=lambda f: -f["points"] / f["max"])[:2]
    explanation = (f"Fit {total}/100 ({label}) - a ranking aid, not a bid recommendation. Strongest factors: "
                   + "; ".join(f"{f['label']} ({f['detail']})" for f in top) + ".")
    return {"fit_score": total, "fit_label": label, "fit_factors": factors, "fit_explanation": explanation,
            "review_reasons": reasons}


def prefs_for(tenant: Tenant) -> dict:
    return {**DEFAULT_PREFS, **(tenant.tender_prefs or {})}


def process(db: Session, tenant: Tenant, src: Source | None, item: SignalItem, now: datetime,
            entry_method: str = "source", force: bool = False) -> tuple[str, Tender | None]:
    """Turn one notice into a Tender, or return why it was skipped."""
    source_id = src.id if src else None
    existing = db.scalar(select(Tender).where(Tender.tenant_id == tenant.id, Tender.source_id == source_id,
                                              Tender.source_ref == item.ref))
    prefs = prefs_for(tenant)
    include, negative = tenant_keywords(db, tenant.id)
    include = [p for p in include + list(prefs.get("include_terms") or []) if len(p) > 2]
    exclude = list(prefs.get("exclude_terms") or [])
    extra = item.extra or {}
    title = str(extra.get("title") or item.text.split(". ")[0])[:500]
    text = item.text if title in item.text else f"{title}. {item.text}"
    strong, support, excluded = match_scope(text, include, exclude)
    if not force:
        if excluded and not any(t in ("interior", "interiors", "fit-out", "fitout") for t in strong):
            return "excluded_out_of_scope", None
        if not strong:
            return "not_relevant", None
    facts = extract(text, extra)
    loc_text = str(extra.get("location") or "")
    loc = location.extract_locations(f"{loc_text}. {text}" if loc_text else text)
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.tenant_id == tenant.id))
    areas = profile.service_areas if profile else []
    distance, inside = _service_distance(loc, areas)
    service_cities = {(a.get("city") or "").lower() for a in areas if a.get("city")}
    sc = score(strong, support, loc, distance, inside, service_cities, facts, prefs, now)
    chash = content_hash(text)
    if existing is None and facts["reference_no"]:
        dup = db.scalar(select(Tender).where(Tender.tenant_id == tenant.id, Tender.reference_no == facts["reference_no"]))
        if dup:
            return "duplicate", dup
    t = existing or Tender(tenant_id=tenant.id, source_id=source_id, source_ref=item.ref, entry_method=entry_method,
                           retrieved_at=now)
    if existing and existing.content_hash == chash:
        return "unchanged", existing
    t.title, t.description, t.document_url, t.content_hash = title, text[:4000], item.url, chash
    t.structured = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in extra.items()} or None
    t.authority, t.reference_no = facts["authority"], facts["reference_no"]
    t.matched_terms, t.work_type = strong + support, work_type(text)
    t.location_text = loc_text or ", ".join(x for x in (loc.get("locality"), loc.get("city")) if x) or None
    t.city, t.locality, t.pin, t.pin_status = loc.get("city"), loc.get("locality"), loc.get("pin"), loc.get("pin_status", "none")
    t.distance_km, t.within_service_area = distance, inside
    t.estimated_value, t.value_text = facts["estimated_value"], facts["value_text"]
    t.emd_value, t.emd_text = facts["emd_value"], facts["emd_text"]
    t.published_at = item.published_at or parse_time(extra.get("published_at"))
    t.deadline, t.deadline_text = facts["deadline"], facts["deadline_text"]
    for k, v in sc.items():
        setattr(t, k, v)
    if existing is None:
        db.add(t)
    db.flush()
    return ("updated" if existing else "stored"), t


def tender_sources(db: Session) -> list[Source]:
    return db.scalars(select(Source).where(Source.content_kind == "tenders").order_by(Source.id)).all()


def refresh(db: Session, tenant: Tenant, trigger: str = "manual") -> dict:
    """Fetch from every eligible tender source and update this workspace's tenders."""
    now = utcnow()
    prefs = prefs_for(tenant)
    include, _ = tenant_keywords(db, tenant.id)
    phrases = list(dict.fromkeys(["interior", "furniture", "fit-out", "renovation"] + list(prefs.get("include_terms") or [])
                                 + [p for p in include if len(p.split()) <= 3]))[:10]
    results, totals = [], {}
    for src in tender_sources(db):
        refresh_source_state(db, src, now)
        ok, reason = source_eligibility(src, now)
        if not ok:
            results.append({"source_id": src.id, "source": src.name, "status": "skipped", "reason": reason})
            continue
        if src.connector not in ("demo_tenders", "rss", "json_api", "webhook"):
            results.append({"source_id": src.id, "source": src.name, "status": "skipped",
                            "reason": "Not a searchable tender connector"})
            continue
        ctx = FetchContext(src=src, since=now - timedelta(days=60), phrases=phrases, db=db)
        try:
            items = fetch_with_retry(ctx)
        except SourceBlocked as exc:
            src.health_status, src.last_error, src.last_error_at = "blocked", str(exc), now
            src.error_count += 1
            db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, error=str(exc)))
            results.append({"source_id": src.id, "source": src.name, "status": "blocked", "reason": str(exc)})
            continue
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"[:500]
            src.health_status, src.last_error, src.last_error_at = "error", msg, now
            src.error_count += 1
            db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, error=msg, attempts=3))
            results.append({"source_id": src.id, "source": src.name, "status": "error", "reason": msg})
            continue
        counts: dict[str, int] = {}
        quota_hit = False
        for item in items:
            if src.quota_used_today >= src.quota_daily:
                quota_hit = True
                break
            src.quota_used_today += 1
            try:
                outcome, _ = process(db, tenant, src, item, now)
            except Exception as exc:
                db.add(IngestionError(source_id=src.id, tenant_id=tenant.id, item_ref=item.ref,
                                      error=f"{type(exc).__name__}: {exc}"[:500]))
                outcome = "error"
            counts[outcome] = counts.get(outcome, 0) + 1
            totals[outcome] = totals.get(outcome, 0) + 1
        src.last_success_at = now
        if src.health_status == "error":
            src.health_status = "active"
        results.append({"source_id": src.id, "source": src.name, "status": "quota_limited" if quota_hit else "ok",
                        "fetched": len(items), "outcomes": counts,
                        "reason": "; ".join(x for x in ["Daily quota reached" if quota_hit else "", *ctx.notes] if x)})
    tenant.tenders_refreshed_at = now
    db.flush()
    return {"refreshed_at": now.isoformat() + "Z", "trigger": trigger, "totals": totals, "sources": results}


def rescore_all(db: Session, tenant: Tenant) -> int:
    """Re-run extraction and scoring after preferences or the business profile change."""
    now = utcnow()
    n = 0
    for t in db.scalars(select(Tender).where(Tender.tenant_id == tenant.id)).all():
        item = SignalItem(ref=t.source_ref, text=t.description, published_at=t.published_at, url=t.document_url,
                          extra={**(t.structured or {}), "title": t.title})
        t.content_hash = ""  # force recompute
        src = db.get(Source, t.source_id) if t.source_id else None
        process(db, tenant, src, item, now, entry_method=t.entry_method, force=True)
        n += 1
    return n
