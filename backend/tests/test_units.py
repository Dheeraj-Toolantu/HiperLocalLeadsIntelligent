"""Unit tests for extraction, location intelligence and scoring guardrails."""
from datetime import datetime, timedelta

from app.services import extraction, location, scoring


def _score(text, signal_type="post", hours=1):
    matched, _ = extraction.match_keywords(text, ["interior designer", "modular kitchen", "home renovation"], [])
    ex = extraction.classify_and_extract(text, signal_type, ["Interior design"], matched)
    loc = location.extract_locations(text)
    now = datetime(2026, 12, 18)
    return ex, loc, scoring.score_lead(ex, loc, now - timedelta(hours=hours), now, 0)


def test_brd_example_wakad():
    ex, loc, sc = _score("I recently purchased a flat in Wakad, Pune. Looking for a good interior designer.")
    assert ex["intent_category"] == "explicit"
    assert loc["locality"] == "Wakad" and loc["city"] == "Pune"
    assert loc["location_type"] == "service" and loc["location_confidence"] == "medium"
    assert loc["pin"] is None and loc["pin_status"] == "unknown"  # never derived from locality
    assert ex["budget"] is None and ex["timeline"] is None  # not stated -> null
    assert "not a purchase probability" in sc["score_explanation"]


def test_explicit_vs_research_vs_weak():
    e1, _, s1 = _score("Need an interior designer for my 2BHK in Baner next month, budget 8 lakh")
    e2, _, s2 = _score("What should I consider before home renovation? Tips please")
    e3, _, s3 = _score("Nice modular kitchen design!", signal_type="comment")
    assert e1["intent_category"] == "time_bound"
    assert e2["intent_category"] == "research"
    assert e3["intent_category"] == "weak"
    assert s1["score"] > s2["score"] > 0
    assert s3["score"] <= scoring.WEAK_SIGNAL_CAP


def test_author_location_not_assumed_as_service_area():
    _, loc, _ = _score("I live in Kothrud but need an interior designer for my new flat in Hinjewadi")
    assert loc["locality"] == "Hinjewadi" and loc["location_type"] == "service"
    kinds = {o["resolved"]: o["type"] for o in loc["other_locations"]}
    assert kinds["Kothrud, Pune"] == "author_stated"


def test_ambiguous_location_kept_unassigned():
    _, loc, sc = _score("Can anyone suggest a good interior designer in Shivaji Nagar?")
    assert loc["location_type"] == "unknown" and loc["locality"] is None
    assert sc["needs_human_review"]


def test_pin_validation():
    _, ok, _ = _score("Looking for modular kitchen in Viman Nagar 411014")
    assert ok["pin"] == "411014" and ok["pin_status"] == "validated"
    _, bad, _ = _score("Need home renovation, PIN 411999")
    assert bad["pin"] is None and bad["pin_status"] == "unverified"
    _, conflict, _ = _score("Need modular kitchen for flat in Baner 411057")
    assert conflict["pin"] is None and conflict["pin_status"] == "conflict"


def test_weights_guardrail_engagement_never_outweighs_need():
    ex = extraction.classify_and_extract("Liked a post about modular kitchen", "engagement", [], ["modular kitchen"])
    loc = location.extract_locations("")
    now = datetime(2026, 12, 18)
    sc = scoring.score_lead(ex, loc, now, now, related_count=10)
    assert sc["score"] <= scoring.WEAK_SIGNAL_CAP
