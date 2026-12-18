from __future__ import annotations

import json
from datetime import datetime

from .models import Lead, Source, User
from .security import decrypt
from .services.extraction import INTENT_CATEGORIES
from .services.location import LOCATION_TYPE_LABELS

REVIEW_OUTCOMES = {
    "none": "Not reviewed",
    "qualified": "Qualified",
    "not_relevant": "Not relevant",
    "duplicate": "Duplicate",
    "already_contacted": "Already contacted",
    "needs_review": "Needs review",
}
WORKFLOW_STATUSES = {
    "new": "New",
    "reviewed": "Reviewed",
    "qualified": "Qualified",
    "not_relevant": "Not relevant",
    "assigned": "Assigned",
    "contacted": "Contacted (where permitted)",
    "converted": "Converted",
    "closed": "Closed",
}


def iso(d: datetime | None) -> str | None:
    return d.isoformat() + "Z" if d else None


def user_dict(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "tenant_id": u.tenant_id,
            "email_verified": u.email_verified, "active": u.active, "last_login_at": iso(u.last_login_at),
            "created_at": iso(u.created_at)}


def contactability(lead: Lead) -> dict:
    """Separate statuses for public business contact, volunteered contact, consent and opt-out (section 12)."""
    volunteered = bool(lead.volunteered_contact_enc)
    business = bool(lead.business_contact)
    consent = lead.consent_status == "granted"
    outreach_eligible = (not lead.suppressed and not lead.opted_out and not lead.deidentified
                         and ((volunteered and consent) or business))
    if lead.deidentified:
        summary = "Record de-identified"
    elif lead.opted_out or lead.suppressed:
        summary = "Suppressed / opted out - excluded from outreach"
    elif volunteered and consent:
        summary = f"Volunteered contact with consent ({(lead.consent or {}).get('channel', 'n/a')})"
    elif business:
        summary = "Business-published contact route only"
    else:
        summary = "Not established - a public post is not marketing consent"
    return {
        "public_business_contact": "available" if business else "none",
        "volunteered_contact": "available" if volunteered else "none",
        "consent": lead.consent_status,
        "opt_out": "opted_out" if lead.opted_out else "none",
        "suppressed": lead.suppressed,
        "outreach_eligible": outreach_eligible,
        "summary": summary,
    }


def lead_dict(lead: Lead, sources: dict[int, Source], users: dict[int, User], detail: bool = False,
              reveal_contact: bool = False) -> dict:
    src = sources.get(lead.source_id)
    d = {
        "id": lead.id,
        "search_id": lead.search_id,
        "source": {"id": lead.source_id, "name": src.name if src else "?", "type": src.source_type if src else "?"},
        "source_ref": lead.source_ref,
        "source_url": lead.source_url,
        "signal_type": lead.signal_type,
        "evidence": lead.evidence,
        "source_published_at": iso(lead.source_published_at),
        "retrieved_at": iso(lead.retrieved_at),
        "intent_category": lead.intent_category,
        "intent_label": INTENT_CATEGORIES.get(lead.intent_category, lead.intent_category),
        "intent_confidence": lead.intent_confidence,
        "requirement_summary": lead.requirement_summary,
        "product_service": lead.product_service,
        "budget": lead.budget,
        "timeline": lead.timeline,
        "country": lead.country, "state": lead.state, "city": lead.city, "locality": lead.locality,
        "location_type": lead.location_type,
        "location_type_label": LOCATION_TYPE_LABELS.get(lead.location_type, lead.location_type),
        "location_confidence": lead.location_confidence,
        "pin": lead.pin, "pin_status": lead.pin_status, "pin_raw": lead.pin_raw,
        "score": lead.score, "score_label": lead.score_label, "confidence": lead.confidence,
        "needs_human_review": lead.needs_human_review, "review_reasons": lead.review_reasons,
        "is_duplicate": lead.is_duplicate, "duplicate_of": lead.duplicate_of,
        "review_outcome": lead.review_outcome,
        "review_outcome_label": REVIEW_OUTCOMES.get(lead.review_outcome, lead.review_outcome),
        "workflow_status": lead.workflow_status,
        "workflow_status_label": WORKFLOW_STATUSES.get(lead.workflow_status, lead.workflow_status),
        "owner": ({"id": lead.owner_id, "name": users[lead.owner_id].name} if lead.owner_id in users else None),
        "next_action": lead.next_action, "next_action_date": iso(lead.next_action_date),
        "matched_keywords": lead.matched_keywords,
        "contactability": contactability(lead),
        "deidentified": lead.deidentified,
        "created_at": iso(lead.created_at),
    }
    if detail:
        d.update({
            "author_ref": lead.author_ref,
            "intent_signals": lead.intent_signals,
            "requirement_details": lead.requirement_details,
            "extraction": lead.extraction,
            "location_provenance": lead.location_provenance,
            "location_evidence": lead.location_evidence,
            "other_locations": lead.other_locations,
            "pin_provenance": lead.pin_provenance,
            "lat": lead.lat, "lng": lead.lng, "coords_reliable": lead.coords_reliable,
            "score_factors": lead.score_factors, "score_explanation": lead.score_explanation,
            "scoring_version": lead.scoring_version, "model_version": lead.model_version,
            "related_count": lead.related_count,
            "business_contact": lead.business_contact,
            "consent": lead.consent,
        })
        if reveal_contact and lead.volunteered_contact_enc:
            raw = decrypt(lead.volunteered_contact_enc)
            d["volunteered_contact"] = json.loads(raw) if raw else None
    return d


def source_dict(s: Source, include_config: bool = False) -> dict:
    from .services.connectors import REGISTRY
    from .services.ingestion import source_eligibility

    ok, reason = source_eligibility(s)
    d = {
        "id": s.id, "name": s.name, "source_type": s.source_type, "connector": s.connector, "owner": s.owner,
        "access_method": s.access_method, "permitted_fields": s.permitted_fields,
        "purpose_restrictions": s.purpose_restrictions, "terms_note": s.terms_note,
        "retention_days": s.retention_days, "rate_limit_per_hour": s.rate_limit_per_hour,
        "quota_daily": s.quota_daily, "quota_used_today": s.quota_used_today,
        "cost_per_1k_items": s.cost_per_1k_items, "permission_status": s.permission_status,
        "legal_review_ref": s.legal_review_ref, "review_date": iso(s.review_date), "enabled": s.enabled,
        "health_status": s.health_status, "last_success_at": iso(s.last_success_at), "last_error": s.last_error,
        "last_error_at": iso(s.last_error_at), "error_count": s.error_count,
        "eligible": ok, "eligibility_reason": reason,
        "searchable": bool(REGISTRY.get(s.connector) and REGISTRY[s.connector].fetch),
        "connector_label": REGISTRY[s.connector].label if s.connector in REGISTRY else s.connector,
        "has_secret": bool(s.secret_enc),
        "content_kind": s.content_kind or "signals",
        "owner_tenant_id": s.owner_tenant_id,
        "requests_this_hour": s.rate_requests or 0,
    }
    if include_config:
        d["config"] = {k: v for k, v in (s.config or {}).items() if k != "anchor"}
    return d
