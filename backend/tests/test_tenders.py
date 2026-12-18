"""Tender finder: extraction, scoring, workflow, imports and tenant isolation."""
from datetime import datetime, timedelta, timezone

from conftest import login

from app.services import tenders as svc


def test_extract_only_stated_facts():
    f = svc.extract("Tender No: ABC/2026/77. Organisation: Demo Board. Estimated Cost: Rs. 1.2 crore. "
                    "EMD Rs 2,40,000. Bid Submission End Date: 05-02-2027 15:00")
    assert f["reference_no"] == "ABC/2026/77" and f["authority"] == "Demo Board"
    assert f["estimated_value"] == 12_000_000 and f["emd_value"] == 240_000
    assert f["deadline"] == datetime(2027, 2, 5, 9, 30)  # 15:00 IST stored as UTC
    none = svc.extract("Supply of interior furniture. Dates will be announced later.")
    assert none["deadline"] is None and none["estimated_value"] is None and none["reference_no"] is None


def test_scope_matching_and_exclusions():
    strong, support, excluded = svc.match_scope("Office fit-out with gypsum false ceiling", [], [])
    assert "fit-out" in strong and "false ceiling" in strong and "gypsum" in support and not excluded
    assert svc.match_scope("Road resurfacing works", [], [])[0] == []


def test_listing_and_summary(client, owner):
    r = client.get("/api/tenders", headers=owner).json()
    titles = [t["title"] for t in r["items"]]
    assert not any("medical consumables" in t.lower() or "storm water" in t.lower() for t in titles)
    assert r["summary"]["good_fit"] >= 4 and r["refreshed_at"]
    top = r["items"][0]
    assert top["fit_score"] >= 75 and top["within_service_area"] is True
    assert sum(f["points"] for f in top["fit_factors"]) == top["fit_score"]
    eoi = next(t for t in r["items"] if t["title"].startswith("Expression of Interest"))
    assert eoi["status"] == "deadline_unknown" and eoi["deadline"] is None
    assert any("Deadline not stated" in x for x in eoi["review_reasons"])
    open_only = client.get("/api/tenders", headers=owner, params={"status": ["open", "closing_soon"]}).json()
    assert all(t["status"] in ("open", "closing_soon") for t in open_only["items"])
    closed = client.get("/api/tenders", headers=owner, params={"status": ["closed"]}).json()["items"]
    assert closed and all(t["days_left"] < 0 for t in closed)


def test_decision_workflow_and_audit(client, owner, researcher):
    t = client.get("/api/tenders", headers=owner).json()["items"][1]
    r = client.patch(f"/api/tenders/{t['id']}", headers=researcher,
                     json={"decision": "preparing_bid", "note": "Site visit booked"})
    assert r.status_code == 200 and r.json()["decision"] == "preparing_bid" and r.json()["notes"][-1]["text"] == "Site visit booked"
    assert client.patch(f"/api/tenders/{t['id']}", headers=researcher, json={"decision": "maybe"}).status_code == 400
    marketing = login(client, "marketing@wakadinteriors.example.com")
    assert client.patch(f"/api/tenders/{t['id']}", headers=marketing, json={"decision": "won"}).status_code == 403
    audit = client.get("/api/compliance/audit", headers=login(client, "compliance@wakadinteriors.example.com")).text
    assert "tenders.updated" in audit


def test_tenant_isolation(client):
    other = login(client, "owner@other.example.com")
    mine = client.get("/api/tenders", headers=login(client, "owner@wakadinteriors.example.com")).json()["items"]
    assert client.get(f"/api/tenders/{mine[0]['id']}", headers=other).status_code == 404
    assert all(t["id"] not in {m["id"] for m in mine} for t in client.get("/api/tenders", headers=other).json()["items"])


def test_manual_entry_and_duplicate_reference(client, owner):
    dl = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=20)).isoformat() + "Z"
    body = {"title": "Interior works for municipal school staff room", "authority": "Demo School Board",
            "reference_no": "DSB/2026/INT-1", "location": "Aundh, Pune", "deadline": dl,
            "estimated_value": 2500000, "emd": 50000, "document_url": "https://tenders.example.gov.in/n/1"}
    r = client.post("/api/tenders", headers=owner, json=body)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["entry_method"] == "manual" and t["locality"] == "Aundh" and t["estimated_value"] == 2500000
    assert t["status"] == "open" and t["fit_label"] == "Strong fit"
    assert client.post("/api/tenders", headers=owner, json=body).status_code == 409


def test_csv_upload_requires_rights_and_imports(client, owner):
    csv_text = ("ref,title,authority,reference_no,location,deadline,estimated_value,emd,url\n"
                "u1,Modular furniture supply for hostel,Demo University,DU/2026/F-9,\"Kothrud, Pune\","
                f"{(datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=10)):%Y-%m-%d},900000,18000,https://tenders.example.gov.in/u1\n"
                "u2,x,,,,,,,\n")
    files = {"file": ("tenders.csv", csv_text, "text/csv")}
    assert client.post("/api/tenders/upload", headers=owner, files=files).status_code == 400
    r = client.post("/api/tenders/upload", headers=owner, files=files, data={"rights_confirmed": "true"}).json()
    assert r == {"rows": 2, "counts": {"stored": 1, "invalid": 1}}
    t = next(x for x in client.get("/api/tenders", headers=owner, params={"q": "hostel"}).json()["items"])
    assert t["reference_no"] == "DU/2026/F-9" and t["locality"] == "Kothrud" and t["emd_value"] == 18000


def test_preferences_rescore(client, owner):
    before = {t["id"]: t["fit_score"] for t in client.get("/api/tenders", headers=owner).json()["items"]}
    r = client.put("/api/tenders/preferences", headers=owner,
                   json={"min_value": 100000, "max_value": 300000000, "include_terms": [], "exclude_terms": []})
    assert r.status_code == 200 and r.json()["rescored"] >= len(before)
    after = {t["id"]: t for t in client.get("/api/tenders", headers=owner).json()["items"]}
    mumbai = next(t for t in after.values() if t["city"] == "Mumbai")
    assert next(f for f in mumbai["fit_factors"] if f["key"] == "value")["points"] == 20
    assert client.put("/api/tenders/preferences", headers=owner, json={"min_value": 5, "max_value": 1}).status_code == 400


def test_refresh_and_export(client, owner):
    r = client.post("/api/tenders/refresh", headers=owner).json()
    demo = next(s for s in r["sources"] if s["source"].startswith("Tender notices"))
    assert demo["status"] == "ok" and demo["outcomes"].get("unchanged", 0) >= 6
    pending = next(s for s in r["sources"] if s["source"].startswith("Government e-procurement"))
    assert pending["status"] == "skipped" and "pending" in pending["reason"]
    exp = client.get("/api/tenders/export", headers=owner)
    assert exp.status_code == 200 and exp.text.startswith("id,fit_score")
    # tender sources never feed the lead pipeline
    searches = client.get("/api/searches", headers=owner).json()
    assert searches
