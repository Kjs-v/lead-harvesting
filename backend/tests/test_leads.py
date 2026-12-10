import time

from conftest import TASK, agent_call, lead

from app.leads.normalize import normalize_domain, normalize_name, phone_e164


def test_normalize():
    assert normalize_domain("https://WWW.Bello-Foods.ng/contact?x=1") == "bello-foods.ng"
    assert normalize_name("Bello Foods Pvt. Ltd.") == normalize_name("BELLO FOODS LIMITED") == "bello foods"
    assert normalize_name("Nestlé S.A.") == "nestle"
    assert normalize_name("شركة الأغذية") != ""
    assert phone_e164("0803 123 4567", "NG") == "+2348031234567"
    assert phone_e164("12345", "NG") is None


def test_dashboard_requires_login(client):
    assert client.get("/api/leads", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/leads", headers={"Authorization": ""}).status_code == 401


def test_agent_signature_checks(client):
    assert agent_call(client, "POST", "/internal/agent/heartbeat", {"version": "1"}).status_code == 200
    assert agent_call(client, "POST", "/internal/agent/heartbeat", {"version": "1"}, secret="x" * 40).status_code == 401
    old = int(time.time()) - 3600
    assert agent_call(client, "POST", "/internal/agent/heartbeat", {"version": "1"}, ts=old).status_code == 401
    # The admin token must not open the agent API
    assert client.post("/internal/agent/heartbeat", json={"version": "1"}).status_code == 401


def test_task_claim_once(client):
    tid = client.post("/api/leads/tasks", json=TASK).json()["id"]
    first = agent_call(client, "POST", "/internal/agent/claim-tasks").json()
    assert [t["id"] for t in first["tasks"]] == [tid]
    assert agent_call(client, "POST", "/internal/agent/claim-tasks").json()["tasks"] == []
    client.post(f"/api/leads/tasks/{tid}/run")
    assert len(agent_call(client, "POST", "/internal/agent/claim-tasks").json()["tasks"]) == 1


def test_ingest_merge_and_score(client):
    tid = client.post("/api/leads/tasks", json=TASK).json()["id"]
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("osm:1", task_id=tid)]}).json()
    assert r["results"] == {"osm:1": "added"}
    # Same key again -> seen; same domain from another source -> merged
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("osm:1", task_id=tid),
        lead("web:9", task_id=tid, source="web_search", name="Bello Foods Limited", website="http://bellofoods.ng",
             contacts=[{"email": "Sales@BelloFoods.ng", "email_badge": "verified"},
                       {"name": "Ade Bello", "role": "Purchase Manager", "email": "ade@bellofoods.ng", "email_badge": "likely"}]),
    ]}).json()
    assert r["results"] == {"osm:1": "seen", "web:9": "merged"}
    page = client.get("/api/leads").json()
    assert page["total"] == 1
    c = page["items"][0]
    assert c["category"] == "prospect" and c["nurture_until"] == "2027-03-01"
    assert {x["email"] for x in c["contacts"]} == {"sales@bellofoods.ng", "ade@bellofoods.ng"}
    assert next(x for x in c["contacts"] if x["email"] == "sales@bellofoods.ng")["email_badge"] == "verified"
    assert c["score"] >= 70 and any("product match" in r for r in c["score_reasons"])
    detail = client.get(f"/api/leads/{c['id']}").json()
    assert len(detail["evidence"]) == 2


def test_active_demand_and_needs_contact(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("rfq:1", kind="active_demand", name="Accra Sweets", website=None, country="GH", contacts=[],
             requirement="Need 2 containers cream wafers monthly"),
        lead("osm:2", name="Kano Wholesale", website="https://kanowholesale.example", contacts=[]),
    ]})
    cats = {c["name"]: c["category"] for c in client.get("/api/leads").json()["items"]}
    assert cats == {"Accra Sweets": "active_demand", "Kano Wholesale": "needs_contact"}
    assert client.get("/api/leads", params={"q": "containers"}).json()["total"] == 1


def test_blocklist_and_suppression(client):
    client.post("/api/leads/blocklist", json={"type": "customer", "value": "Nestle"})
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("x:1", name="Nestlé S.A.", website="https://nestle.com")]}).json()
    assert r["results"]["x:1"] == "blocked"  # legal suffix and accents ignored
    client.post("/api/leads/blocklist", json={"type": "domain", "value": "nestle.com"})
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("x:2", name="Nestle India", website="https://www.nestle.com/in", contacts=[])]}).json()
    assert r["results"]["x:2"] == "blocked"

    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("y:1")]})
    cid = next(c["id"] for c in client.get("/api/leads").json()["items"] if c["name"] == "Bello Foods Ltd")
    assert client.delete(f"/api/leads/{cid}", params={"opt_out": True}).status_code == 204
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("y:2", name="Other name", website="https://other.example", contacts=[{"phone": "+2348031234567", "phone_badge": "likely"}])]}).json()
    assert r["results"]["y:2"] == "suppressed"


def test_keep_rule_contact_only(client):
    tid = client.post("/api/leads/tasks", json=dict(TASK, keep_rule="contact_only")).json()["id"]
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("k:1", task_id=tid, contacts=[])]}).json()
    assert r["results"]["k:1"] == "skipped"


def test_low_score_goes_to_review_and_fuzzy_duplicate(client):
    tid = client.post("/api/leads/tasks", json=dict(TASK, min_score=90)).json()["id"]
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("r:1", task_id=tid, contacts=[], buyer_type=None)]})
    assert client.get("/api/leads").json()["total"] == 0
    review = client.get("/api/leads", params={"in_review": True}).json()
    assert review["total"] == 1
    cid = review["items"][0]["id"]
    assert client.post(f"/api/leads/{cid}/review", params={"approve": True}).json() == {"approved": True}
    assert client.get("/api/leads").json()["total"] == 1

    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("r:2", name="Bello Food Ltd", website="https://bello2.example", contacts=[])]})
    dup = client.get("/api/leads", params={"in_review": True}).json()["items"][0]
    assert dup["possible_duplicate_of"] == cid
    merged = client.post(f"/api/leads/{dup['id']}/merge-into/{cid}").json()
    assert len(merged["evidence"]) == 2 and client.get(f"/api/leads/{dup['id']}").status_code == 404


def test_activities_wrong_number_and_feedback(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("a:1")]})
    c = client.get("/api/leads").json()["items"][0]
    contact = c["contacts"][0]
    d = client.post(f"/api/leads/{c['id']}/activities", json={"type": "wrong_number", "contact_id": contact["id"]}).json()
    assert d["contacts"][0]["phone_badge"] == "dead" and d["contacts"][0]["whatsapp"] is False
    d = client.post(f"/api/leads/{c['id']}/activities", json={"type": "feedback", "feedback": "bad"}).json()
    assert d["feedback"] == "bad" and d["score"] < c["score"]
    d = client.patch(f"/api/leads/{c['id']}", json={"status": "contacted"}).json()
    assert [a["type"] for a in d["activities"]][:1] == ["status"]


def test_export_csv_escapes_formulas(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("e:1", name="=HYPERLINK(\"x\")")]})
    text = client.get("/api/leads/export.csv").text
    assert "'=HYPERLINK" in text and "sales@bellofoods.ng [likely]" in text


def test_reports_and_status(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("s:1")]})
    rep = client.get("/api/leads/reports").json()
    assert rep["total"] == 1 and rep["verified_contact_rate"] == 1.0 and rep["by_source"] == {"osm": 1}
    assert rep["by_country"] == {"NG": 1}
    assert client.get("/api/leads/agent-status").json()["online"] is False
    agent_call(client, "POST", "/internal/agent/heartbeat", {"version": "0.1"})
    assert client.get("/api/leads/agent-status").json()["online"] is True


def test_bad_ingest_input_rejected(client):
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("b:1", website="javascript:alert(1)")]})
    assert r.status_code == 422


def test_found_date_filter(client):
    from datetime import datetime, timedelta, timezone
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("d:1")]})
    now = datetime.now(timezone.utc)
    iso = lambda d: d.isoformat()
    assert client.get("/api/leads", params={"found_from": iso(now - timedelta(hours=1)), "found_to": iso(now + timedelta(hours=1))}).json()["total"] == 1
    assert client.get("/api/leads", params={"found_from": iso(now + timedelta(hours=1))}).json()["total"] == 0
    assert client.get("/api/leads", params={"found_to": iso(now - timedelta(hours=1))}).json()["total"] == 0
    # A browser in India sends its local midnight with an offset; it must still match.
    ist = timezone(timedelta(hours=5, minutes=30))
    assert client.get("/api/leads", params={"found_from": iso((now - timedelta(hours=1)).astimezone(ist))}).json()["total"] == 1
    assert "Date found (UTC)" in client.get("/api/leads/export.csv").text


def test_k6_unrequested_buyer_types_go_to_review(client):
    task = {**TASK, "name": "Coffee AU", "products": ["Spray-Dried Instant Coffee"], "units": ["unit1"], "countries": ["AU"],
            "buyer_types": ["importer", "distributor", "retail_chain", "brand"], "min_score": 0}
    tid = client.post("/api/leads/tasks", json=task).json()["id"]
    common = {"task_id": tid, "country": "AU", "products": ["instant coffee"], "units": ["unit1"]}
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("k6:imp", name="Sydney Coffee Importers", website="https://sci.example", buyer_type="importer",
             contacts=[{"email": "buy@sci.example", "email_badge": "likely"}], **common),
        lead("k6:cafe", name="Cibo Espresso", website="https://cibo.example", buyer_type="horeca",
             contacts=[{"email": "info@cibo.example", "email_badge": "likely"}], **common),
        lead("k6:unk", name="Scenovia", website="https://scenovia.example", buyer_type=None,
             contacts=[{"email": "hello@scenovia.example", "email_badge": "likely"}], **common),
        lead("k6:rfq", kind="active_demand", name="Harbour Hotel Group", website="https://harbour.example", buyer_type="horeca",
             requirement="RFQ instant coffee sticks", contacts=[{"email": "rfq@harbour.example", "email_badge": "likely"}], **common),
    ]})
    names = lambda **p: {c["name"] for c in client.get("/api/leads", params=p).json()["items"]}
    assert names() >= {"Sydney Coffee Importers", "Harbour Hotel Group"}       # wanted type, and a buyer request
    assert not names() & {"Cibo Espresso", "Scenovia"}
    assert names(in_review=True) >= {"Cibo Espresso", "Scenovia"}
    cafe = next(c for c in client.get("/api/leads", params={"in_review": True}).json()["items"] if c["name"] == "Cibo Espresso")
    assert any("buyer type 'horeca' is not one this task asked for" in r for r in cafe["score_reasons"])


# ---------- 0.2.1: run report details, Review list, column upgrade ----------
def test_ingest_says_which_new_leads_went_to_review(client):
    task = {**TASK, "buyer_types": ["importer"], "min_score": 0}
    tid = client.post("/api/leads/tasks", json=task).json()["id"]
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("v021:imp", task_id=tid),
        lead("v021:shop", task_id=tid, name="Lagos Corner Shop", website="https://corner.example", buyer_type="retailer",
             contacts=[{"email": "hi@corner.example", "email_badge": "likely"}]),
    ]}).json()
    assert r["results"] == {"v021:imp": "added", "v021:shop": "added"}
    assert r["review"] == ["v021:shop"]
    # Sent again: "seen", and not listed as Review again
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("v021:shop", task_id=tid)]}).json()
    assert r == {"results": {"v021:shop": "seen"}, "review": []}


def test_run_report_details_saved_and_shown(client):
    tid = client.post("/api/leads/tasks", json=TASK).json()["id"]
    details = {"notes": ["Map search skipped: this task has no cities"],
               "dropped": {"already_checked": 62, "junk_site": 3}, "sent": {"added": 2, "review": 1}}
    rep = {"task_id": tid, "source": "web_search", "started_at": "2026-12-10T06:15:50+00:00",
           "finished_at": "2026-12-10T06:17:00+00:00", "status": "ok", "found": 67, "new_leads": 3, "details": details}
    assert agent_call(client, "POST", "/internal/agent/runs", rep).status_code == 200
    # An older agent without details still works
    old = {k: v for k, v in rep.items() if k != "details"}
    assert agent_call(client, "POST", "/internal/agent/runs", old).status_code == 200
    runs = client.get(f"/api/leads/tasks/{tid}/runs").json()
    assert runs[1]["details"] == details and runs[0]["details"] is None
    # Oversized details are refused (the agent API must not store unlimited data)
    big = {**rep, "details": {"notes": ["x" * 9000]}}
    assert agent_call(client, "POST", "/internal/agent/runs", big).status_code == 422


def test_upgrade_schema_adds_missing_column_and_keeps_data():
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.pool import StaticPool

    from app.leads.db import upgrade_schema
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as c:  # a database made by 0.2.0: no "details" column
        c.execute(text("CREATE TABLE leads_task_runs (id INTEGER PRIMARY KEY, task_id INTEGER, source VARCHAR(50), "
                       "started_at TIMESTAMP, finished_at TIMESTAMP, status VARCHAR(20), found INTEGER, new_leads INTEGER, error TEXT)"))
        c.execute(text("INSERT INTO leads_task_runs VALUES (1, 1, 'osm', '2026-12-10', NULL, 'ok', 5, 1, NULL)"))
    assert upgrade_schema(engine) == ["leads_task_runs.details"]
    assert "details" in {c["name"] for c in inspect(engine).get_columns("leads_task_runs")}
    assert upgrade_schema(engine) == []  # second start: nothing to do
    with engine.begin() as c:
        assert c.execute(text("SELECT found, details FROM leads_task_runs")).one() == (5, None)


def test_agent_status_shows_version(client):
    agent_call(client, "POST", "/internal/agent/heartbeat", {"version": "0.2.1", "info": {}})
    assert client.get("/api/leads/agent-status").json()["version"] == "0.2.1"
