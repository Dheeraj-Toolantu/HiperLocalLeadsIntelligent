"""Live-source connectors, exercised against mocked HTTP endpoints (no network)."""
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.services import connectors

from conftest import login

NOW = datetime.now(timezone.utc)
ISO = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731


def _router(routes: dict, log: list):
    def handler(req: httpx.Request) -> httpx.Response:
        log.append(req)
        key = f"{req.method} {req.url.host}{req.url.path}"
        fn = routes.get(key)
        if fn is None:
            return httpx.Response(404, json={"error": "not mocked: " + key})
        return fn(req)
    return httpx.MockTransport(handler)


@pytest.fixture
def mock_http():
    log: list[httpx.Request] = []
    routes: dict = {}
    connectors.TRANSPORT = _router(routes, log)
    yield routes, log
    connectors.TRANSPORT = None


@pytest.fixture(scope="module")
def admin(client):
    return login(client, "admin@platform.example.com")


def _create(client, admin, **body):
    body.setdefault("permitted_fields", ["text", "timestamp", "url", "author_ref"])
    r = client.post("/api/sources", json=body, headers=admin)
    assert r.status_code == 200, r.text
    return r.json()


def _approve(client, admin, sid):
    r = client.post(f"/api/sources/{sid}/permission", headers=admin,
                    json={"permission_status": "approved", "legal_review_ref": "TEST-1",
                          "review_date": ISO(NOW + timedelta(days=90))})
    assert r.status_code == 200, r.text


REDDIT_POSTS = {"data": {"children": [
    {"data": {"name": "t3_abc1", "title": "Need interior designer for 2BHK in Wakad, Pune",
              "selftext": "Possession next month, budget 8 lakh. Any reliable recommendations?",
              "created_utc": NOW.timestamp() - 3600, "permalink": "/r/pune/comments/abc1/x/", "author": "flatowner1"}},
    {"data": {"name": "t3_abc2", "title": "Hiring interior designer - job opening",
              "selftext": "We are hiring", "created_utc": NOW.timestamp() - 7200,
              "permalink": "/r/pune/comments/abc2/y/", "author": "agency"}},
    {"data": {"name": "t3_old", "title": "Old interior designer question", "selftext": "",
              "created_utc": NOW.timestamp() - 40 * 86400, "permalink": "/r/pune/comments/old/z/", "author": "a"}},
    {"data": {"name": "t3_nsfw", "title": "nsfw interior designer", "over_18": True,
              "created_utc": NOW.timestamp(), "permalink": "/r/pune/comments/n/", "author": "b"}},
]}}


def _reddit_routes(routes):
    routes["POST www.reddit.com/api/v1/access_token"] = lambda r: httpx.Response(
        200, json={"access_token": "tok123", "token_type": "bearer"})
    routes["GET oauth.reddit.com/r/pune/search"] = lambda r: (
        httpx.Response(200, json=REDDIT_POSTS, headers={"x-ratelimit-remaining": "99"})
        if r.headers.get("authorization") == "Bearer tok123" else httpx.Response(401))


def test_connector_catalogue_and_secret_never_returned(client, admin):
    cat = client.get("/api/sources/connectors", headers=admin).json()["connectors"]
    keys = {c["key"] for c in cat}
    assert {"rss", "reddit_api", "youtube_api", "json_api", "webhook"} <= keys
    s = _create(client, admin, name="Secret check", connector="youtube_api", secret="AIza-very-secret", config={})
    assert s["has_secret"] is True
    assert "AIza-very-secret" not in json.dumps(s)
    listed = client.get("/api/sources", headers=admin).text
    assert "AIza-very-secret" not in listed
    # required config is enforced
    r = client.post("/api/sources", headers=admin, json={"name": "Bad", "connector": "reddit_api", "config": {}})
    assert r.status_code == 400 and "Client ID" in r.text


def test_reddit_search_end_to_end(client, admin, owner, mock_http):
    routes, log = mock_http
    _reddit_routes(routes)
    s = _create(client, admin, name="Reddit test", connector="reddit_api", secret="shh",
                config={"client_id": "cid", "user_agent": "web:leadintel-test:1.0 (by /u/tester)",
                        "subreddits": "pune"})
    assert s["source_type"] == "official_api" and s["permission_status"] == "pending"

    # dry run is allowed before approval and stores nothing
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["interior designer"]}).json()
    assert t["ok"] and t["fetched"] == 2 and t["requests"] == 2  # token + search; old + nsfw dropped
    tok_req = next(r for r in log if r.url.path == "/api/v1/access_token")
    assert tok_req.headers["authorization"].startswith("Basic ")
    search_req = next(r for r in log if r.url.path == "/r/pune/search")
    assert search_req.headers["user-agent"].startswith("web:leadintel-test")
    assert search_req.url.params["q"] == '"interior designer"'

    # a pending source is skipped by searches
    srch = client.post("/api/searches", headers=owner, json={
        "name": "Reddit Pune", "offering": "Interior design", "source_ids": [s["id"]],
        "include_phrases": ["interior designer"], "negative_phrases": ["hiring", "job"], "city": "Pune",
        "date_range_days": 7, "min_score": 0}).json()
    run = client.post(f"/api/searches/{srch['id']}/run", headers=owner).json()
    assert run["source_results"][0]["status"] == "skipped"

    _approve(client, admin, s["id"])
    run = client.post(f"/api/searches/{srch['id']}/run", headers=owner).json()
    res = run["source_results"][0]
    assert res["status"] == "ok", res
    assert res["outcomes"].get("stored") == 1 and res["outcomes"].get("excluded_negative_keyword") == 1
    leads = client.get("/api/leads", headers=owner, params={"search_id": srch["id"]}).json()["items"]
    lead = next(l for l in leads if "Wakad" in l["evidence"])
    assert lead["source_url"] == "https://www.reddit.com/r/pune/comments/abc1/x/"
    assert lead["locality"] == "Wakad" and lead["budget"]
    # no contact details are ever produced by a connector
    assert not lead.get("business_contact") and lead["contactability"]["outreach_eligible"] is False


def test_access_refusal_blocks_without_retry(client, admin, mock_http):
    routes, log = mock_http
    routes["POST www.reddit.com/api/v1/access_token"] = lambda r: httpx.Response(401, json={"error": "invalid_grant"})
    s = _create(client, admin, name="Reddit bad key", connector="reddit_api", secret="wrong",
                config={"client_id": "cid", "user_agent": "web:x:1 (by /u/x)", "subreddits": ["pune"]})
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={}).json()
    assert t["ok"] is False and t["blocked"] and "HTTP 401" in t["error"]
    assert len(log) == 1  # refused once, never retried


def test_hourly_rate_limit(client, admin, mock_http):
    routes, _ = mock_http
    _reddit_routes(routes)
    s = _create(client, admin, name="Reddit rate", connector="reddit_api", secret="shh", rate_limit_per_hour=3,
                config={"client_id": "cid", "user_agent": "web:x:1 (by /u/x)", "subreddits": ["pune"]})
    assert client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["x"]}).json()["ok"]
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["x"]}).json()
    assert t["ok"] is False and "Hourly request limit (3)" in t["error"]


def test_youtube_comments(client, admin, mock_http):
    routes, log = mock_http
    routes["GET www.googleapis.com/youtube/v3/search"] = lambda r: httpx.Response(200, json={"items": [
        {"id": {"videoId": "vid1"}}, {"id": {"videoId": "vid2"}}]})

    def threads(r):
        if r.url.params["videoId"] == "vid2":
            return httpx.Response(403, json={"error": {"errors": [{"reason": "commentsDisabled"}]}})
        return httpx.Response(200, json={"items": [{"snippet": {"topLevelComment": {"id": "c1", "snippet": {
            "textOriginal": "Can you do modular kitchen in Baner, Pune? Need it within 3 weeks",
            "publishedAt": ISO(NOW - timedelta(hours=5)), "authorChannelId": {"value": "UC123"}}}}}]})
    routes["GET www.googleapis.com/youtube/v3/commentThreads"] = threads
    s = _create(client, admin, name="YT", connector="youtube_api", secret="key1", config={"max_videos": 5})
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["modular kitchen"]}).json()
    assert t["ok"], t
    assert t["fetched"] == 1 and t["sample"][0]["url"] == "https://www.youtube.com/watch?v=vid1&lc=c1"
    assert t["sample"][0]["signal_type"] == "comment"
    assert log[0].url.params["regionCode"] == "IN" and log[0].url.params["key"] == "key1"

    routes["GET www.googleapis.com/youtube/v3/search"] = lambda r: httpx.Response(
        403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["x"]}).json()
    assert t["blocked"] and "quotaExceeded" in t["error"]


ATOM = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Alert</title>
<entry><id>tag:alerts,1</id><title type="html">Looking for &lt;b&gt;interior designer&lt;/b&gt; in Kothrud</title>
<link href="https://news.example.in/a1"/><published>{ISO(NOW - timedelta(hours=2))}</published>
<content type="html">Family wants full home interiors, 3BHK, Pune</content></entry>
<entry><id>tag:alerts,2</id><title>Stale</title><link href="https://news.example.in/a2"/>
<published>{ISO(NOW - timedelta(days=30))}</published></entry>
</feed>"""


def test_rss_atom_and_robots(client, admin, mock_http):
    routes, _ = mock_http
    routes["GET feeds.example.in/robots.txt"] = lambda r: httpx.Response(200, text="User-agent: *\nAllow: /")
    routes["GET feeds.example.in/alerts.xml"] = lambda r: httpx.Response(200, text=ATOM)
    s = _create(client, admin, name="Alerts", connector="rss", config={"urls": "https://feeds.example.in/alerts.xml"})
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={}).json()
    assert t["ok"] and t["fetched"] == 1
    assert t["sample"][0]["text"].startswith("Looking for interior designer in Kothrud")

    routes["GET feeds.example.in/robots.txt"] = lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /")
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={}).json()
    assert t["blocked"] and "robots.txt disallows" in t["error"]


def test_json_api_paging_and_mapping(client, admin, mock_http):
    routes, log = mock_http

    def mentions(r):
        assert r.headers["x-api-key"] == "prov-key"
        if r.url.params.get("cursor") == "p2":
            return httpx.Response(200, json={"data": {"results": [
                {"id": 2, "title": "Need wardrobe work", "body": "Hinjewadi flat", "created_at": ISO(NOW)}]},
                "meta": {}})
        return httpx.Response(200, json={"data": {"results": [
            {"id": 1, "title": "Interior designer needed", "body": "Aundh 2BHK", "created_at": ISO(NOW),
             "link": "https://provider.example/m/1"}]}, "meta": {"next": "p2"}})
    routes["GET api.provider.example/v1/mentions"] = mentions
    s = _create(client, admin, name="Provider", connector="json_api", secret="prov-key", config={
        "url": "https://api.provider.example/v1/mentions", "auth_type": "header", "auth_header": "X-API-Key",
        "items_path": "data.results", "query_param": "q", "next_path": "meta.next", "cursor_param": "cursor",
        "max_pages": "3",
        "fields": '{"ref":"id","text":["title","body"],"published_at":"created_at","url":"link"}'})
    t = client.post(f"/api/sources/{s['id']}/test", headers=admin, json={"phrases": ["interior designer"]}).json()
    assert t["ok"], t
    assert t["fetched"] == 2 and t["sample"][0]["text"] == "Interior designer needed. Aundh 2BHK"
    assert len(log) == 2


def test_signed_webhook(client, admin, owner):
    s = _create(client, admin, name="Push provider", connector="webhook", secret="whsec")
    body = json.dumps({"items": [
        {"ref": "p-1", "text": "Need interior designer for 3BHK in Balewadi, Pune, budget 12 lakh",
         "published_at": ISO(NOW), "url": "https://provider.example/p-1"},
        {"ref": "p-1", "text": "dup"}, {"text": "no ref"}]}).encode()
    sig = connectors.sign_webhook("whsec", body)
    r = client.post(f"/api/sources/{s['id']}/webhook", content=body, headers={"X-LeadIntel-Signature": "sha256=bad"})
    assert r.status_code == 401
    r = client.post(f"/api/sources/{s['id']}/webhook", content=body, headers={"X-LeadIntel-Signature": sig})
    assert r.status_code == 409  # not approved yet
    _approve(client, admin, s["id"])
    r = client.post(f"/api/sources/{s['id']}/webhook", content=body, headers={"X-LeadIntel-Signature": sig})
    assert r.json() == {"accepted": 1, "duplicate": 1, "invalid": 1, "over_quota": 0}

    srch = client.post("/api/searches", headers=owner, json={
        "name": "Push", "offering": "Interior design", "source_ids": [s["id"]],
        "include_phrases": ["interior designer"], "city": "Pune", "date_range_days": 7, "min_score": 0}).json()
    run = client.post(f"/api/searches/{srch['id']}/run", headers=owner).json()
    assert run["source_results"][0]["outcomes"].get("stored") == 1, run


def test_parse_time_formats():
    assert connectors.parse_time("Tue, 10 Jun 2025 04:00:00 GMT") == datetime(2025, 6, 10, 4)
    assert connectors.parse_time("2025-06-10T09:30:00+05:30") == datetime(2025, 6, 10, 4)
    assert connectors.parse_time(1749528000) == datetime(2025, 6, 10, 4)
    assert connectors.parse_time("nonsense") is None
    assert time.time() > 0
