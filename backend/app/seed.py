"""Seed a demo environment: platform admin, a pilot workspace (Pune / interior design),
a governed source registry, the Appendix A sample search, and some review activity.

All businesses, people and posts are fictional. Run:  python -m app.seed [--reset]
"""
from __future__ import annotations

import sys
from datetime import timedelta

from sqlalchemy import select

from .db import Base, SessionLocal, engine
from .models import BusinessProfile, Keyword, Lead, SavedSearch, Source, Tender, Tenant, User, utcnow
from .security import hash_password
from .services import ingestion
from .services import tenders as tender_svc
from .services.keywords import heuristic_suggestions

DEMO_PASSWORD = "Demo@12345"


def seed(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.scalar(select(User.id).limit(1)):
        print("Database already seeded - use --reset to recreate.")
        return
    now = utcnow()

    db.add(User(email="admin@platform.example.com", name="Platform Admin", role="platform_admin",
                password_hash=hash_password(DEMO_PASSWORD), email_verified=True))

    t = Tenant(name="Wakad Interiors Studio (demo)", slug="wakad-interiors", plan="pilot")
    t2 = Tenant(name="Other Workspace (isolation demo)", slug="other-workspace", plan="pilot")
    db.add_all([t, t2])
    db.flush()
    users = [
        ("owner@wakadinteriors.example.com", "Anika Rao", "account_admin"),
        ("research@wakadinteriors.example.com", "Vikram Shah", "researcher"),
        ("marketing@wakadinteriors.example.com", "Meera Joshi", "marketing"),
        ("compliance@wakadinteriors.example.com", "Farhan Ali", "compliance"),
    ]
    for email, name, role in users:
        db.add(User(tenant_id=t.id, email=email, name=name, role=role, password_hash=hash_password(DEMO_PASSWORD),
                    email_verified=True))
    db.add(User(tenant_id=t2.id, email="owner@other.example.com", name="Other Owner", role="account_admin",
                password_hash=hash_password(DEMO_PASSWORD), email_verified=True))
    db.add(BusinessProfile(
        tenant_id=t.id, company_name="Wakad Interiors Studio (demo)", industry="interior_design",
        offerings=["Interior design", "Modular kitchen", "Home renovation", "Wardrobe design"],
        description="We design and execute home interiors, modular kitchens, wardrobes and renovation for apartments in west Pune.",
        ideal_customer="New flat owners and families renovating 1-3 BHK apartments in Wakad, Hinjewadi, Baner and nearby.",
        website="https://wakadinteriors.example.com",
        service_areas=[{"country": "India", "state": "Maharashtra", "city": "Pune", "locality": "Wakad", "pin": "411057",
                        "radius_km": 10, "pin_status": "validated"}]))
    db.add(BusinessProfile(tenant_id=t2.id, company_name="Other Workspace (isolation demo)", industry="real_estate",
                           offerings=["Flats for sale"], service_areas=[]))

    anchor = now.isoformat()
    review = now + timedelta(days=180)
    common_fields = ["text", "timestamp", "url", "author_ref"]
    sources = [
        Source(name="Community Forum (demo dataset)", source_type="public_web", connector="demo_corpus",
               owner="Product + Legal", access_method="Public forum pages permitted by site terms and robots directives (demo corpus)",
               permitted_fields=common_fields, purpose_restrictions="Demand discovery only; no profiling of individuals.",
               terms_note="Fictional dataset for pilot demonstration.", retention_days=90, rate_limit_per_hour=120,
               quota_daily=500, cost_per_1k_items=0.5, permission_status="approved", legal_review_ref="LR-2026-014 (demo)",
               review_date=review, config={"corpus": "community_forum", "anchor": anchor}),
        Source(name="Licensed Social Listening Provider (sandbox)", source_type="licensed_provider", connector="demo_corpus",
               owner="Procurement", access_method="Provider API under licence - documented rights to supply and process",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="B2B lead research; no resale of raw data.",
               terms_note="Author handles not licensed - not stored.", retention_days=60, rate_limit_per_hour=60,
               quota_daily=200, cost_per_1k_items=4.0, permission_status="approved", legal_review_ref="LIC-2026-007 (demo)",
               review_date=review, config={"corpus": "licensed_provider", "anchor": anchor}),
        Source(name="Public Q&A Platform API (official)", source_type="official_api", connector="demo_corpus",
               owner="Product", access_method="Official developer API - commercial-use approval pending",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Pending platform approval.",
               retention_days=30, quota_daily=100, cost_per_1k_items=1.0, permission_status="pending",
               config={"corpus": "public_qa_api", "anchor": anchor}),
        Source(name="Regional Classifieds Feed", source_type="public_web", connector="demo_corpus", owner="Product",
               access_method="Public listings", permitted_fields=["text", "timestamp"],
               purpose_restrictions="Terms changed - automated collection no longer permitted.",
               terms_note="Revoked after terms change; collection stopped (no workaround).", retention_days=30,
               quota_daily=100, permission_status="revoked", legal_review_ref="LR-2026-003 (demo)",
               last_error="Access permission revoked - collection stopped", last_error_at=now - timedelta(days=2),
               error_count=1, config={"corpus": "classifieds", "anchor": anchor}),
        Source(name="First-party enquiry form", source_type="first_party_form", connector="enquiry_form",
               owner="Workspace", access_method="Voluntary submission with notice and consent",
               permitted_fields=["text", "timestamp", "contact"], purpose_restrictions="Respond to the enquiry only.",
               retention_days=365, quota_daily=1000, permission_status="approved", legal_review_ref="LR-2026-001 (demo)",
               review_date=review),
        Source(name="Licensed data upload (CSV/JSON)", source_type="licensed_upload", connector="upload",
               owner="Workspace", access_method="File upload of data the customer is licensed to process",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Licence confirmation required per upload.",
               retention_days=90, quota_daily=2000, permission_status="approved", legal_review_ref="LR-2026-009 (demo)",
               review_date=review),
        Source(name="Google Alerts / RSS feeds", source_type="public_web", connector="rss", owner="Product",
               access_method="Publisher-provided RSS/Atom feeds; robots.txt checked on every run",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Awaiting legal review.",
               terms_note="Replace the example URL with your own Google Alerts feed URLs.", retention_days=30,
               quota_daily=200, permission_status="pending",
               config={"urls": ["https://feeds.example.org/home-improvement.xml"]}),
        Source(name="Reddit (official Data API)", source_type="official_api", connector="reddit_api",
               owner="Product + Legal", access_method="OAuth app-only token; Reddit Data API terms",
               permitted_fields=["text", "timestamp", "url", "author_ref"],
               purpose_restrictions="Demand discovery only. Reply on Reddit; no off-platform contact harvesting.",
               terms_note="Commercial use needs Reddit's approval - record it before approving. Add client ID, "
                          "User-Agent and secret.", retention_days=30, rate_limit_per_hour=60, quota_daily=500,
               permission_status="pending", config={"subreddits": ["pune", "IndianHomeDecor", "indianrealestate"]}),
        Source(name="YouTube comments (Data API v3)", source_type="official_api", connector="youtube_api",
               owner="Product", access_method="Google API key; YouTube API Services Terms",
               permitted_fields=["text", "timestamp", "url"],
               purpose_restrictions="Demand discovery only; data refreshed or deleted within 30 days.",
               terms_note="Add an API key from Google Cloud Console (YouTube Data API v3).", retention_days=30,
               rate_limit_per_hour=60, quota_daily=500, permission_status="pending",
               config={"region_code": "IN", "relevance_language": "en", "max_videos": 10, "video_lookback_days": 60}),
        # Tender sources (public procurement notices -> Tenders page)
        Source(name="Tender notices (demo dataset)", source_type="public_web", connector="demo_tenders",
               content_kind="tenders", owner="Product", access_method="Fictional tender notices for demonstration",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Bid discovery only.",
               terms_note="Fictional dataset for pilot demonstration.", retention_days=365, quota_daily=500,
               permission_status="approved", legal_review_ref="LR-2026-021 (demo)", review_date=review,
               config={"anchor": anchor}),
        Source(name="Government e-procurement RSS feeds", source_type="public_web", connector="rss",
               content_kind="tenders", owner="Product + Legal",
               access_method="RSS feeds published by procurement portals; robots.txt checked on every run",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Bid discovery only.",
               terms_note="Add the portal's published RSS feed URLs and confirm its terms allow automated reading.",
               retention_days=365, quota_daily=500, permission_status="pending",
               config={"urls": ["https://tenders.example.gov.in/rss/latest-tenders.xml"]}),
        Source(name="Tender aggregator API (licensed)", source_type="licensed_provider", connector="json_api",
               content_kind="tenders", owner="Procurement",
               access_method="Subscription API from a tender information service",
               permitted_fields=["text", "timestamp", "url"], purpose_restrictions="Per subscription terms.",
               terms_note="Configure the provider's endpoint, key and field mapping (title, authority, reference_no, "
                          "deadline, estimated_value, emd, location).", retention_days=365, quota_daily=1000,
               permission_status="pending",
               config={"url": "https://api.tender-provider.example/v1/tenders", "auth_type": "bearer",
                       "items_path": "data", "query_param": "q",
                       "fields": {"ref": "id", "text": ["title", "description"], "published_at": "published_on",
                                  "url": "notice_url", "title": "title", "authority": "organisation",
                                  "reference_no": "tender_no", "deadline": "bid_end_date",
                                  "estimated_value": "estimated_value", "emd": "emd", "location": "location"}}),
        Source(name="Facebook Page & Instagram (Wakad Interiors)", source_type="official_api", connector="meta_graph",
               owner_tenant_id=t.id, owner="Wakad Interiors Studio",
               access_method="Meta Graph API with the business's own Page access token",
               permitted_fields=["text", "timestamp", "url"],
               purpose_restrictions="Comments on the business's own posts; reply on Facebook / Instagram.",
               terms_note="Connect the Page ID, Instagram Business account ID and a Page access token. "
                          "Hashtag search needs Meta's Instagram Public Content Access review.",
               retention_days=30, quota_daily=500, permission_status="pending",
               config={"modes": ["page_comments", "ig_comments"], "posts_per_run": 25, "api_version": "v23.0"}),
    ]
    db.add_all(sources)
    db.flush()
    for s in sources:
        ingestion.refresh_source_state(db, s, now)

    # Keywords: AI suggestions; accept Appendix A phrases + relevant ones, keep the rest as suggestions
    sugg = heuristic_suggestions("interior design, modular kitchen, home renovation, wardrobes",
                                 ["interior designer", "modular kitchen", "home renovation", "home interiors"],
                                 "interior_design", "Pune")
    accept = {"looking for interior designer", "need interior designer", "need home renovation",
              "modular kitchen quotation", "planning home interiors", "interior designer", "modular kitchen",
              "home renovation", "home interiors", "interior decorator", "wardrobe design", "false ceiling",
              "recommend interior designer", "jobs", "hiring", "course", "diy tutorial", "internship", "vacancy",
              "office interiors", "turnkey interiors", "how much does home renovation cost"}
    for s in sugg:
        db.add(Keyword(tenant_id=t.id, phrase=s["phrase"], kind=s["kind"], group=s["group"],
                       status="accepted" if s["phrase"] in accept else "suggested", origin="ai"))
    db.add(Keyword(tenant_id=t.id, phrase="office interiors", kind="synonym", group="Synonyms", status="accepted", origin="user"))
    db.flush()

    owner = db.scalar(select(User).where(User.email == users[0][0]))
    researcher = db.scalar(select(User).where(User.email == users[1][0]))
    include = [k.phrase for k in db.scalars(select(Keyword).where(Keyword.tenant_id == t.id, Keyword.status == "accepted",
                                                                  Keyword.kind != "negative")).all()]
    search = SavedSearch(
        tenant_id=t.id, name="Interiors & modular kitchens - Pune (Appendix A)", offering="Interior design and modular kitchens",
        source_ids=[sources[0].id, sources[1].id, sources[2].id, sources[3].id], include_phrases=include,
        negative_phrases=["jobs", "hiring", "course", "diy tutorial"], date_range_days=7, country="India",
        state="Maharashtra", city="Pune", locality="", pin="", radius_km=None, min_score=0, schedule_hours=24,
        next_run_at=now + timedelta(hours=24), created_by=owner.id)
    search2 = SavedSearch(
        tenant_id=t.id, name="Wakad 411057 + 10 km, score 40+", offering="Interior design", source_ids=[sources[0].id, sources[1].id],
        include_phrases=include, negative_phrases=["jobs", "hiring", "course", "diy tutorial"], date_range_days=7,
        country="India", state="Maharashtra", city="Pune", locality="Wakad", pin="411057", radius_km=10, min_score=40,
        created_by=owner.id)
    db.add_all([search, search2])
    db.flush()
    ingestion.run_search(db, search, "manual")
    ingestion.run_search(db, search2, "manual")

    # Tender finder: preferences and a first refresh from the demo tender source
    t.tender_prefs = {"min_value": 500000, "max_value": 20000000, "include_terms": ["office interiors"], "exclude_terms": []}
    tender_svc.refresh(db, t, "seed")
    first = db.scalars(select(Tender).where(Tender.tenant_id == t.id).order_by(Tender.fit_score.desc())).first()
    if first:
        first.decision, first.owner_id = "shortlisted", owner.id
        first.notes = [{"by": owner.name, "at": now.isoformat() + "Z", "text": "Check past-experience criteria before the pre-bid meeting."}]

    # Some review activity so dashboards and the feedback loop have data
    leads = db.scalars(select(Lead).where(Lead.search_id == search.id, Lead.is_duplicate.is_(False))
                       .order_by(Lead.score.desc())).all()
    for i, l in enumerate(leads):
        if l.score >= 55 and i < 6:
            l.review_outcome, l.workflow_status = "qualified", "qualified"
            if i < 3:
                l.owner_id, l.workflow_status = researcher.id, "assigned"
                l.next_action = "Review evidence and reply via the source's permitted channel"
        elif l.intent_category in ("research", "weak"):
            l.review_outcome, l.workflow_status = "not_relevant", "not_relevant"
    ingestion.ingest_enquiry(db, t, sources[4], {
        "name": "Demo Enquirer", "email": "enquirer@example.com", "phone": None,
        "requirement": "Need an interior designer for my 2BHK flat, modular kitchen and wardrobes.",
        "city": "Pune", "locality": "Wakad", "pin": "411057", "budget": "Rs 9 lakh", "timeline": "next month",
        "consent": True, "consent_channel": "email", "consent_purpose": "Respond to this enquiry"})
    db.commit()
    print("Seeded. Demo users (password %s):" % DEMO_PASSWORD)
    for email, _, role in users:
        print(f"  {role:15s} {email}")
    print("  platform_admin  admin@platform.example.com")


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)
