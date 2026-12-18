"""BRD section 17 - acceptance criteria, exercised through the API."""
import csv
import io

from openpyxl import load_workbook


def test_ac1_register_verify_define_service_and_geography(client):
    r = client.post("/api/auth/register", json={"company_name": "Test Co", "name": "T", "email": "t@test.example.com",
                                                "password": "Passw0rd!", "industry": "interior_design"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": "t@test.example.com", "password": "Passw0rd!"}).status_code == 403
    assert client.post(f"/api/auth/verify-email/{r.json()['dev_verification_token']}").status_code == 200
    tok = client.post("/api/auth/login", json={"email": "t@test.example.com", "password": "Passw0rd!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    r = client.put("/api/workspace/profile", headers=h, json={
        "company_name": "Test Co", "industry": "interior_design", "offerings": ["Interior design"],
        "service_areas": [{"country": "India", "state": "Maharashtra", "city": "Pune", "locality": "Wakad",
                           "pin": "411057", "radius_km": 10}]})
    assert r.status_code == 200
    assert r.json()["profile"]["service_areas"][0]["pin_status"] == "validated"


def test_password_reset(client):
    r = client.post("/api/auth/forgot-password", json={"email": "t@test.example.com"})
    tok = r.json()["dev_reset_token"]
    assert client.post("/api/auth/reset-password", json={"token": tok, "password": "N3wpassword"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "t@test.example.com", "password": "N3wpassword"}).status_code == 200


def test_ac2_ai_suggestions_editable(client, owner):
    r = client.post("/api/keywords/generate", headers=owner, json={"description": "home renovation and wardrobes",
                                                                   "offerings": ["wardrobe design"]})
    assert r.status_code == 200 and r.json()["created"]
    kid = r.json()["created"][0]["id"]
    assert client.patch(f"/api/keywords/{kid}", headers=owner, json={"phrase": "edited phrase"}).json()["phrase"] == "edited phrase"
    assert client.patch(f"/api/keywords/{kid}", headers=owner, json={"status": "rejected"}).json()["status"] == "rejected"


def test_ac3_only_permitted_sources(client, owner):
    searches = client.get("/api/searches", headers=owner).json()["searches"]
    s = next(x for x in searches if "Appendix A" in x["name"])
    run = client.post(f"/api/searches/{s['id']}/run", headers=owner).json()
    skipped = {r["source"]: r for r in run["source_results"] if r["status"] == "skipped"}
    assert any("pending" in r["reason"] for r in skipped.values())
    assert any("revoked" in r["reason"] for r in skipped.values())
    sources = {x["id"]: x for x in client.get("/api/sources", headers=owner).json()["sources"]}
    leads = client.get("/api/leads", headers=owner, params={"search_id": s["id"], "page_size": 100}).json()["items"]
    assert leads and all(sources[l["source"]["id"]]["permission_status"] == "approved" for l in leads)
    # idempotent: second run stores nothing new
    assert run["stats"].get("stored", 0) == 0


def test_ac4_every_record_has_evidence(client, owner):
    leads = client.get("/api/leads", headers=owner, params={"page_size": 100}).json()["items"]
    for l in leads:
        assert l["source"]["name"] and l["evidence"] and l["retrieved_at"] and l["intent_confidence"]
    d = client.get(f"/api/leads/{leads[0]['id']}", headers=owner).json()
    assert d["score_factors"] and d["extraction"] and d["location_provenance"]


def test_ac5_ac6_ac7_ac8(client, owner):
    leads = client.get("/api/leads", headers=owner, params={"page_size": 100, "include_duplicates": True}).json()["items"]
    cats = {l["intent_category"] for l in leads}
    assert {"explicit", "research", "weak"} <= cats | {"time_bound"}
    wk = next(l for l in leads if l["source_ref"] == "cf-1009")
    d = client.get(f"/api/leads/{wk['id']}", headers=owner).json()
    assert d["locality"] == "Hinjewadi" and any(o["type"] == "author_stated" for o in d["other_locations"])
    for l in leads:
        if l["pin"]:
            assert l["pin_status"] == "validated"
    assert "not a purchase probability" in d["score_explanation"]


def test_ac9_review_notes_assign(client, owner, researcher):
    leads = client.get("/api/leads", headers=researcher, params={"page_size": 10}).json()["items"]
    lid = next(l["id"] for l in leads if l["signal_type"] != "enquiry")
    for outcome in ("needs_review", "duplicate", "not_relevant", "qualified"):
        assert client.post(f"/api/leads/{lid}/review", headers=researcher, json={"outcome": outcome}).status_code == 200
    assert client.post(f"/api/leads/{lid}/notes", headers=researcher, json={"text": "Call back"}).status_code == 200
    users = client.get("/api/workspace/users", headers=owner).json()["users"]
    r = client.patch(f"/api/leads/{lid}", headers=researcher, json={"owner_id": users[1]["id"], "next_action": "Reply"})
    assert r.status_code == 200 and r.json()["owner"]["id"] == users[1]["id"]
    # contacting is blocked when no permitted contact route exists
    assert client.patch(f"/api/leads/{lid}", headers=researcher, json={"workflow_status": "contacted"}).status_code == 409


def test_ac10_exports_and_suppression(client, owner, compliance, marketing):
    r = client.get("/api/leads/export/file", headers=marketing, params={"fmt": "csv", "mode": "research"})
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert "Consent status" in rows[0] and "Source" in rows[0] and len(rows) > 1
    r = client.get("/api/leads/export/file", headers=marketing, params={"fmt": "xlsx", "mode": "outreach"})
    wb = load_workbook(io.BytesIO(r.content))
    out_rows = list(wb["Leads"].iter_rows(values_only=True))
    assert len(out_rows) == 2  # only the consented enquiry is outreach-eligible
    # suppress the enquirer -> removed from outreach export
    assert client.post("/api/compliance/suppression", headers=compliance,
                       json={"kind": "email", "value": "enquirer@example.com", "reason": "Opt-out"}).json()["leads_suppressed"] == 1
    r = client.get("/api/leads/export/file", headers=marketing, params={"fmt": "csv", "mode": "outreach"})
    assert len(list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))) == 1
    assert r.headers["X-Export-Excluded"] != "0"


def test_ac11_tenant_isolation_roles_audit_deletion(client, owner, other, marketing, compliance, admin):
    lid = client.get("/api/leads", headers=owner, params={"page_size": 1}).json()["items"][0]["id"]
    assert client.get(f"/api/leads/{lid}", headers=other).status_code == 404
    assert client.get("/api/leads", headers=other).json()["total"] == 0
    assert client.post(f"/api/leads/{lid}/review", headers=marketing, json={"outcome": "qualified"}).status_code == 403
    assert client.get("/api/admin/overview", headers=owner).status_code == 403
    assert client.get("/api/admin/overview", headers=admin).status_code == 200
    events = client.get("/api/compliance/audit", headers=compliance).json()["events"]
    assert any(e["action"].startswith("leads.exported") for e in events)
    # deletion request de-identifies and blocks re-ingestion
    r = client.post("/api/compliance/requests", headers=compliance, json={
        "request_type": "deletion", "identifier_kind": "author_ref", "identifier": "riya_homes"}).json()
    done = client.post(f"/api/compliance/requests/{r['id']}/process", headers=compliance, json={"action": "complete"}).json()
    assert done["affected_leads"] >= 2
    searches = client.get("/api/searches", headers=owner).json()["searches"]
    s = next(x for x in searches if "Appendix A" in x["name"])
    client.post(f"/api/searches/{s['id']}/run", headers=owner)
    leads = client.get("/api/leads", headers=owner, params={"page_size": 100, "q": "Baner"}).json()["items"]
    assert not any("2BHK flat in Baner, Pune. Budget around 8 lakh" in l["evidence"] for l in leads)


def test_ac12_source_outage_visible_no_evasion(client, admin, owner):
    srcs = client.get("/api/sources", headers=admin).json()["sources"]
    revoked = next(s for s in srcs if s["permission_status"] == "revoked")
    assert revoked["eligible"] is False and revoked["health_status"] == "blocked"
    forum = next(s for s in srcs if s["name"].startswith("Community Forum"))
    assert client.post(f"/api/sources/{forum['id']}/toggle", headers=admin, params={"action": "pause"}).status_code == 200
    searches = client.get("/api/searches", headers=owner).json()["searches"]
    s = next(x for x in searches if "Appendix A" in x["name"])
    run = client.post(f"/api/searches/{s['id']}/run", headers=owner).json()
    assert any(r["source"] == forum["name"] and r["status"] == "skipped" for r in run["source_results"])
    client.post(f"/api/sources/{forum['id']}/toggle", headers=admin, params={"action": "resume"})


def test_radius_filter(client, owner):
    r = client.get("/api/leads", headers=owner, params={"locality": "Wakad", "city": "Pune", "radius_km": 5,
                                                         "include_unlocated": False, "page_size": 100}).json()
    locs = {l["locality"] for l in r["items"]}
    assert locs and locs <= {"Wakad", "Hinjewadi", "Pimple Saudagar", "Ravet", "Balewadi", "Baner"}
    assert "Kharadi" not in locs


def test_feedback_loop_reversible(client, owner):
    r = client.post("/api/tuning/apply", headers=owner, json={"type": "add_negative", "keyword": "carpenter"})
    cid = r.json()["id"]
    assert client.post(f"/api/tuning/changes/{cid}/revert", headers=owner).json()["status"] == "reverted"


def test_public_enquiry_and_dashboard(client, owner):
    assert client.get("/api/public/enquiry/wakad-interiors").status_code == 200
    r = client.post("/api/public/enquiry/wakad-interiors", json={
        "name": "X", "email": "x@example.com", "requirement": "Need modular kitchen in Baner next week", "consent": True})
    assert r.status_code == 200
    d = client.get("/api/dashboard", headers=owner).json()
    assert d["funnel"][0]["count"] > 0 and d["intent"] and d["sources"]
