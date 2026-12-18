"""Data model (BRD section 12 - lead record, plus tenancy, governance and audit)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(30), default="pilot")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended
    scoring_weights: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Tender finder preferences: {min_value, max_value, include_terms, exclude_terms}
    tender_prefs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    tenders_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # platform_admin | account_admin | researcher | marketing | compliance
    role: Mapped[str] = mapped_column(String(30))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verify_token: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    reset_token: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    reset_expires: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BusinessProfile(Base):
    __tablename__ = "business_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    company_name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(80), default="interior_design")
    offerings: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    ideal_customer: Mapped[str] = mapped_column(Text, default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    # [{country,state,city,locality,pin,radius_km}]
    service_areas: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Keyword(Base):
    __tablename__ = "keywords"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    phrase: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # intent | synonym | question | negative
    group: Mapped[str] = mapped_column(String(80), default="General")
    status: Mapped[str] = mapped_column(String(20), default="suggested")  # suggested | accepted | rejected
    origin: Mapped[str] = mapped_column(String(20), default="ai")  # ai | user | feedback
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Source(Base):
    """Source registry (BRD 11.3) - a governed inventory of data sources."""

    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # official_api | licensed_provider | public_web | trend_data | first_party_form | licensed_upload
    source_type: Mapped[str] = mapped_column(String(40))
    connector: Mapped[str] = mapped_column(String(40))  # demo_corpus | enquiry_form | upload | rss
    owner: Mapped[str] = mapped_column(String(200), default="")
    access_method: Mapped[str] = mapped_column(String(200), default="")
    permitted_fields: Mapped[list] = mapped_column(JSON, default=list)
    purpose_restrictions: Mapped[str] = mapped_column(Text, default="")
    terms_note: Mapped[str] = mapped_column(Text, default="")
    retention_days: Mapped[int] = mapped_column(Integer, default=90)
    rate_limit_per_hour: Mapped[int] = mapped_column(Integer, default=60)
    quota_daily: Mapped[int] = mapped_column(Integer, default=1000)
    quota_used_today: Mapped[int] = mapped_column(Integer, default=0)
    quota_reset_on: Mapped[str] = mapped_column(String(10), default="")
    cost_per_1k_items: Mapped[float] = mapped_column(Float, default=0.0)
    # approved | pending | expired | revoked
    permission_status: Mapped[str] = mapped_column(String(20), default="pending")
    legal_review_ref: Mapped[str] = mapped_column(String(200), default="")
    review_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # kill switch
    # active | paused | error | blocked
    health_status: Mapped[str] = mapped_column(String(20), default="active")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # What the source feeds: "signals" (demand posts -> leads) or "tenders" (public procurement notices)
    content_kind: Mapped[str] = mapped_column(String(20), default="signals")
    # Set for a workspace's own channels (e.g. its Facebook Page): only that workspace may use or see the source
    owner_tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    # Credential (API key / client secret / webhook signing secret) - Fernet-encrypted, never returned by the API
    secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Hourly request budget window (rate_limit_per_hour)
    rate_window_start: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rate_requests: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SourceItem(Base):
    """Buffer for items a licensed provider pushes to a signed webhook; read by saved searches."""

    __tablename__ = "source_items"
    __table_args__ = (UniqueConstraint("source_id", "ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    ref: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    author_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    signal_type: Mapped[str] = mapped_column(String(30), default="post")
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SavedSearch(Base):
    __tablename__ = "saved_searches"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    offering: Mapped[str] = mapped_column(String(200), default="")
    source_ids: Mapped[list] = mapped_column(JSON, default=list)
    include_phrases: Mapped[list] = mapped_column(JSON, default=list)
    negative_phrases: Mapped[list] = mapped_column(JSON, default=list)
    date_range_days: Mapped[int] = mapped_column(Integer, default=7)
    country: Mapped[str] = mapped_column(String(80), default="India")
    state: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    locality: Mapped[str] = mapped_column(String(120), default="")
    pin: Mapped[str] = mapped_column(String(10), default="")
    radius_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_types: Mapped[list] = mapped_column(JSON, default=list)
    min_score: Mapped[int] = mapped_column(Integer, default=0)
    schedule_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchRun(Base):
    __tablename__ = "search_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    search_id: Mapped[int | None] = mapped_column(ForeignKey("saved_searches.id"), nullable=True)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | scheduled
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    source_results: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class IngestionError(Base):
    """Dead-letter store for items / source calls that failed after retries."""

    __tablename__ = "ingestion_errors"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("search_runs.id"), nullable=True)
    item_ref: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("tenant_id", "source_id", "source_ref", name="uq_lead_signal"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    search_id: Mapped[int | None] = mapped_column(ForeignKey("saved_searches.id"), nullable=True, index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    source_ref: Mapped[str] = mapped_column(String(300))
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    signal_type: Mapped[str] = mapped_column(String(20), default="post")  # post | comment | engagement | enquiry
    author_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)  # public handle only, never deanonymised
    evidence: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    source_published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    intent_category: Mapped[str] = mapped_column(String(40))
    intent_confidence: Mapped[str] = mapped_column(String(10))
    intent_signals: Mapped[list] = mapped_column(JSON, default=list)
    requirement_summary: Mapped[str] = mapped_column(Text, default="")
    product_service: Mapped[str | None] = mapped_column(String(200), nullable=True)
    requirement_details: Mapped[list] = mapped_column(JSON, default=list)
    budget: Mapped[str | None] = mapped_column(String(100), nullable=True)
    timeline: Mapped[str | None] = mapped_column(String(100), nullable=True)
    extraction: Mapped[dict] = mapped_column(JSON, default=dict)  # per-field value/evidence/confidence
    matched_keywords: Mapped[list] = mapped_column(JSON, default=list)

    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    city: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    locality: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    location_type: Mapped[str] = mapped_column(String(20), default="unknown")
    location_confidence: Mapped[str] = mapped_column(String(10), default="low")
    location_provenance: Mapped[str] = mapped_column(Text, default="")
    location_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    other_locations: Mapped[list] = mapped_column(JSON, default=list)
    pin: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)  # validated value only
    pin_status: Mapped[str] = mapped_column(String(20), default="unknown")  # validated | unverified | conflict | unknown
    pin_raw: Mapped[str | None] = mapped_column(String(10), nullable=True)
    pin_provenance: Mapped[str] = mapped_column(Text, default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    coords_reliable: Mapped[bool] = mapped_column(Boolean, default=False)

    score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    score_label: Mapped[str] = mapped_column(String(20), default="Low")
    confidence: Mapped[str] = mapped_column(String(10), default="low")
    score_factors: Mapped[list] = mapped_column(JSON, default=list)
    score_explanation: Mapped[str] = mapped_column(Text, default="")
    scoring_version: Mapped[str] = mapped_column(String(30), default="")
    model_version: Mapped[str] = mapped_column(String(60), default="")
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reasons: Mapped[list] = mapped_column(JSON, default=list)

    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    duplicate_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    related_count: Mapped[int] = mapped_column(Integer, default=0)

    # Review outcome (FR-016) and workflow (section 12)
    review_outcome: Mapped[str] = mapped_column(String(30), default="none")
    workflow_status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    next_action: Mapped[str | None] = mapped_column(String(300), nullable=True)
    next_action_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Contactability / consent - separate statuses (section 12 / 11.2)
    business_contact: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # published for business enquiries
    volunteered_contact_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # encrypted
    consent_status: Mapped[str] = mapped_column(String(20), default="none")  # none | granted | withdrawn
    consent: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # source, timestamp, purpose, channel
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    suppressed: Mapped[bool] = mapped_column(Boolean, default=False)
    deidentified: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LeadSearchMatch(Base):
    """Which saved searches matched a lead (a signal is stored once per workspace)."""

    __tablename__ = "lead_search_matches"
    __table_args__ = (UniqueConstraint("lead_id", "search_id", name="uq_lead_search"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("saved_searches.id"), index=True)
    matched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LeadNote(Base):
    __tablename__ = "lead_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SuppressionEntry(Base):
    """Suppression list. Values are stored as SHA-256 hashes of the normalised identifier."""

    __tablename__ = "suppression_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)  # None = global
    kind: Mapped[str] = mapped_column(String(20))  # author_ref | source_url | email | phone | content
    value_hash: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(200), default="")  # masked display value
    reason: Mapped[str] = mapped_column(String(200), default="")
    block_ingestion: Mapped[bool] = mapped_column(Boolean, default=False)  # True for deletion requests
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class DataSubjectRequest(Base):
    __tablename__ = "data_subject_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    request_type: Mapped[str] = mapped_column(String(20))  # access | correction | deletion | complaint | opt_out
    requester_name: Mapped[str] = mapped_column(String(200), default="")
    identifier_kind: Mapped[str] = mapped_column(String(20))  # email | phone | author_ref | source_url
    identifier_enc: Mapped[str] = mapped_column(Text)
    identifier_label: Mapped[str] = mapped_column(String(200), default="")
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | in_progress | completed | rejected
    resolution: Mapped[str] = mapped_column(Text, default="")
    affected_leads: Mapped[int] = mapped_column(Integer, default=0)
    handled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    user_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(30))  # user_action | export | config | compliance | auth | system
    action: Mapped[str] = mapped_column(String(80))
    entity: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class TuningChange(Base):
    """Feedback-loop changes (FR-023): visible and reversible."""

    __tablename__ = "tuning_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    change_type: Mapped[str] = mapped_column(String(30))  # disable_keyword | add_negative | weights
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="applied")  # applied | reverted
    applied_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ExportRecord(Base):
    __tablename__ = "exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    mode: Mapped[str] = mapped_column(String(20))  # research | outreach
    fmt: Mapped[str] = mapped_column(String(10))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    excluded_count: Mapped[int] = mapped_column(Integer, default=0)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Tender(Base):
    """A public procurement notice that matches the workspace's offerings (tender finder)."""

    __tablename__ = "tenders"
    __table_args__ = (UniqueConstraint("tenant_id", "source_id", "source_ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id"), nullable=True)
    source_ref: Mapped[str] = mapped_column(String(300))
    entry_method: Mapped[str] = mapped_column(String(20), default="source")  # source | upload | manual
    title: Mapped[str] = mapped_column(String(500))
    authority: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reference_no: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    document_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    structured: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # structured fields as supplied
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    matched_terms: Mapped[list] = mapped_column(JSON, default=list)
    work_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Location (only from the notice text or a structured field - never guessed)
    location_text: Mapped[str | None] = mapped_column(String(300), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    locality: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pin: Mapped[str | None] = mapped_column(String(10), nullable=True)
    pin_status: Mapped[str] = mapped_column(String(20), default="none")
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    within_service_area: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Money and dates (only when stated)
    estimated_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    emd_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    emd_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    deadline_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Explainable fit
    fit_score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    fit_label: Mapped[str] = mapped_column(String(30), default="Weak fit")
    fit_factors: Mapped[list] = mapped_column(JSON, default=list)
    fit_explanation: Mapped[str] = mapped_column(Text, default="")
    review_reasons: Mapped[list] = mapped_column(JSON, default=list)
    # Workflow
    decision: Mapped[str] = mapped_column(String(30), default="new", index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
