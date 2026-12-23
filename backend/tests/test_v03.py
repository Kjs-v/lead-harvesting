"""Version 0.3: contact departments, name-only people, purchasing / management filters, feed links on tasks."""
from conftest import agent_call, lead


def _send(client, *leads):
    return agent_call(client, "POST", "/internal/agent/leads", {"leads": list(leads)}).json()["results"]


def _contacts(client):
    (company,) = client.get("/api/leads").json()["items"]
    return company, company["contacts"]


def test_departments_and_name_only_people_are_stored(client):
    assert _send(client, lead("web:1", source="web_search", contacts=[
        {"email": "purchase@bellofoods.ng", "email_badge": "likely", "department": "purchasing"},
        {"name": "Ade Bello", "role": "Managing Director", "department": "management"},  # no email / phone
        {"name": "No Title"},  # a name without a job title tells sales nothing: dropped
    ])) == {"web:1": "added"}
    company, contacts = _contacts(client)
    by = {(c["email"] or c["name"]): c for c in contacts}
    assert set(by) == {"purchase@bellofoods.ng", "Ade Bello"}
    assert by["purchase@bellofoods.ng"]["department"] == "purchasing"
    assert by["Ade Bello"]["department"] == "management" and by["Ade Bello"]["email"] is None
    assert "+5 purchasing contact" in company["score_reasons"]
    assert "+5 named person with role" in company["score_reasons"]


def test_name_only_person_does_not_make_a_lead_contactable(client):
    _send(client, lead("osm:1", name="Kano Wholesale", website="https://kano.example",
                       contacts=[{"name": "Musa Bala", "role": "CEO", "department": "management"}]))
    company, contacts = _contacts(client)
    assert company["category"] == "needs_contact" and len(contacts) == 1


def test_later_email_fills_the_name_only_row(client):
    _send(client, lead("web:1", contacts=[{"name": "Ade Bello", "role": "Managing Director", "department": "management"}]))
    _send(client, lead("web:2", contacts=[
        {"name": "Ade Bello", "role": "MD", "email": "ade@bellofoods.ng", "email_badge": "likely"}]))
    _, contacts = _contacts(client)
    (ade,) = [c for c in contacts if c["name"] == "Ade Bello"]  # one row, not two
    assert ade["email"] == "ade@bellofoods.ng" and ade["role"] == "Managing Director" and ade["department"] == "management"
    # A second email for the same person is a new row; the first one is never overwritten.
    _send(client, lead("web:3", contacts=[{"name": "Ade Bello", "role": "MD", "email": "ade.b@bellofoods.ng",
                                           "email_badge": "likely"}]))
    _, contacts = _contacts(client)
    assert {c["email"] for c in contacts if c["name"] == "Ade Bello"} == {"ade@bellofoods.ng", "ade.b@bellofoods.ng"}


def test_bad_department_rejected(client):
    r = agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("x:1", contacts=[{"email": "a@b.ng", "department": "hacking"}])]})
    assert r.status_code == 422


def test_purchasing_and_management_filters(client):
    _send(client,
          lead("a:1", name="Buyer Co", website="https://buyer.example",
               contacts=[{"email": "procurement@buyer.example", "email_badge": "likely", "department": "purchasing"}]),
          lead("a:2", name="Boss Co", website="https://boss.example",
               contacts=[{"email": "info@boss.example", "email_badge": "likely", "department": "general"},
                         {"name": "Jane Doe", "role": "CEO", "department": "management"}]),
          lead("a:3", name="Guess Co", website="https://guess.example",  # a guessed purchasing email does not count
               contacts=[{"email": "purchase@guess.example", "email_badge": "guessed", "department": "purchasing"}]))
    names = lambda **p: {c["name"] for c in client.get("/api/leads", params=p).json()["items"]}
    assert names(category="prospect", has_purchasing="true") == {"Buyer Co"}
    assert names(has_management="true") == {"Boss Co"}
    csv = client.get("/api/leads/export.csv").text
    assert "procurement@buyer.example [purchasing]" in csv and "Jane Doe (CEO)" in csv


def test_task_with_feeds_reaches_the_agent(client):
    from conftest import TASK
    body = dict(TASK, sources=["news_feeds"], feed_urls=["https://www.google.com/alerts/feeds/1/2"])
    r = client.post("/api/leads/tasks", json=body)
    assert r.status_code == 201 and r.json()["feed_urls"] == ["https://www.google.com/alerts/feeds/1/2"]
    (task,) = agent_call(client, "POST", "/internal/agent/claim-tasks").json()["tasks"]
    assert task["sources"] == ["news_feeds"] and task["feed_urls"] == ["https://www.google.com/alerts/feeds/1/2"]
    assert client.post("/api/leads/tasks", json=dict(body, feed_urls=["not a link"])).status_code == 422
    # A tender from a feed is an active-demand lead
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("news_feeds:1", source="news_feeds", kind="tender", name="Tender: instant coffee sachets", website=None,
             contacts=[], requirement="Supply of instant coffee sachets, closing 30 Jan 2027")]})
    (c,) = client.get("/api/leads", params={"category": "active_demand"}).json()["items"]
    assert "+35 tender" in c["score_reasons"]


def test_old_database_gets_new_columns_with_safe_values():
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.pool import StaticPool

    from app.leads.db import upgrade_schema
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as c:  # tables as made by 0.2.1
        c.execute(text("CREATE TABLE leads_search_tasks (id INTEGER PRIMARY KEY, name VARCHAR(200))"))
        c.execute(text("INSERT INTO leads_search_tasks VALUES (1, 'old task')"))
        c.execute(text("CREATE TABLE leads_contacts (id INTEGER PRIMARY KEY, email VARCHAR(254))"))
    assert set(upgrade_schema(engine)) == {"leads_search_tasks.feed_urls", "leads_contacts.department",
                                           "leads_search_tasks.fairs"}
    with engine.begin() as c:
        assert c.execute(text("SELECT feed_urls FROM leads_search_tasks")).scalar() == "[]"
        assert c.execute(text("SELECT fairs FROM leads_search_tasks")).scalar() == "[]"
    assert upgrade_schema(engine) == []


def test_k4_search_ignores_accents_and_turkish_i(client):
    _send(client, lead("osm:tr", name="Gıda Dağıtım A.Ş.", website="https://gida.example", country="TR", city="İstanbul",
                       contacts=[{"phone": "+90 212 555 0101", "phone_badge": "likely"}]))
    found = lambda q: client.get("/api/leads", params={"q": q}).json()["total"]
    assert found("istanbul") == found("İstanbul") == found("ISTANBUL") == 1
    assert found("gida dagitim") == 1 and found("Gıda") == 1
    assert found("ankara") == 0


def test_old_companies_get_search_text_on_start():
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    from app.leads.db import fill_search_text
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as c:
        c.execute(text("CREATE TABLE leads_companies (id INTEGER PRIMARY KEY, name VARCHAR(300), city VARCHAR(100), "
                       "search_text VARCHAR(700))"))
        c.execute(text("INSERT INTO leads_companies VALUES (1, 'Café Ñandú', 'İzmir', NULL), (2, 'Done', NULL, 'done')"))
    assert fill_search_text(engine, batch=1) == 1
    assert fill_search_text(engine) == 0
    with engine.begin() as c:
        assert c.execute(text("SELECT search_text FROM leads_companies ORDER BY id")).scalars().all() == [
            "cafe nandu izmir", "done"]


def test_csv_date_is_really_utc():
    from datetime import datetime, timedelta, timezone

    from app.leads.router_dashboard import _utc
    ist = timezone(timedelta(hours=5, minutes=30))  # what PostgreSQL gives when the connection is in India time
    assert _utc(datetime(2026, 12, 17, 9, 0, tzinfo=ist)).strftime("%Y-%m-%d %H:%M") == "2026-12-17 03:30"
    assert _utc(datetime(2026, 12, 17, 9, 0)).strftime("%H:%M") == "09:00"  # SQLite: already UTC


_SHOWN: set = set()


def _alerts(client, since):
    """Like the page: alerts already shown (lead id + alert time) are skipped, because each check reads a little
    back (ALERT_LAG) so a lead saved late in a slow batch is not missed."""
    r = client.get("/api/leads/alerts", params={"since": since}).json()
    fresh = [c for c in r["items"] if (c["id"], c["alert_at"]) not in _SHOWN]
    _SHOWN.update((c["id"], c["alert_at"]) for c in r["items"])
    return r, [c["name"] for c in fresh]


def test_alerts_read_a_little_back_so_late_saved_leads_are_not_missed(client):
    from datetime import datetime

    from app.leads.router_dashboard import ALERT_LAG
    r = client.get("/api/leads/alerts", params={"since": "2026-01-01T00:00:00Z"}).json()
    behind = datetime.now(datetime.fromisoformat(r["now"]).tzinfo) - datetime.fromisoformat(r["now"])
    assert ALERT_LAG.total_seconds() >= 60 and behind >= ALERT_LAG


def test_alerts_for_new_requests_from_known_companies_and_review_approvals(client):
    _SHOWN.clear()
    start = client.get("/api/leads/alerts").json()
    assert start["items"] == [] and start["now"]
    since = start["now"]
    # 1. An existing ordinary prospect...
    _send(client, lead("osm:1", name="Bello Foods Ltd", products=[], buyer_type=None,
                       contacts=[{"email": "x@bellofoods.ng", "email_badge": "unconfirmed"}]))
    r, names = _alerts(client, since)
    assert names == []  # not hot: no pop-up
    since = r["now"]
    # ...later posts a buy request: pop-up, although the company is not new.
    _send(client, lead("rfq:1", kind="active_demand", requirement="2 containers of wafers"))
    r, names = _alerts(client, since)
    assert names == ["Bello Foods Ltd"]
    since = r["now"]
    # The same company merged again with plain prospect evidence: already hot, no second pop-up.
    _send(client, lead("osm:2"))
    r, names = _alerts(client, since)
    assert names == []
    since = r["now"]
    # 2. A hot lead held in Review pops up only when a manager approves it.
    tid = client.post("/api/leads/tasks", json={"name": "t", "sources": ["osm"], "min_score": 100}).json()["id"]
    _send(client, lead("rfq:2", task_id=tid, kind="active_demand", name="Accra Sweets", website="https://accra.example",
                       country="GH", requirement="Need wafers",
                       contacts=[{"phone": "+233 24 129 4537", "phone_badge": "likely"}]))
    review = client.get("/api/leads", params={"in_review": "true"}).json()["items"]
    (held,) = [c for c in review if c["name"] == "Accra Sweets"]
    r, names = _alerts(client, since)
    assert names == []
    since = r["now"]
    assert client.post(f"/api/leads/{held['id']}/review", params={"approve": "true"}).status_code == 200
    r, names = _alerts(client, since)
    assert names == ["Accra Sweets"] and r["items"][0]["alert_at"]


def test_alert_index_is_added_to_an_existing_table():
    from sqlalchemy import create_engine, inspect, text

    from app.leads.db import upgrade_indexes
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE leads_companies (id INTEGER PRIMARY KEY, alert_at TIMESTAMP)"))
    assert upgrade_indexes(engine) == ["ix_leads_companies_alert_at"]
    assert upgrade_indexes(engine) == []
    assert "ix_leads_companies_alert_at" in {ix["name"] for ix in inspect(engine).get_indexes("leads_companies")}


def test_alert_read_point_never_moves_back_before_the_page_opened(client):
    from datetime import datetime
    start = client.get("/api/leads/alerts").json()["now"]
    r = client.get("/api/leads/alerts", params={"since": start}).json()
    assert datetime.fromisoformat(r["now"]) >= datetime.fromisoformat(start)
