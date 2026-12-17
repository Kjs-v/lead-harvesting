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
    assert set(upgrade_schema(engine)) == {"leads_search_tasks.feed_urls", "leads_contacts.department"}
    with engine.begin() as c:
        assert c.execute(text("SELECT feed_urls FROM leads_search_tasks")).scalar() == "[]"
    assert upgrade_schema(engine) == []
