"""Version 0.4: trade fair exhibitor lists (Anuga, ISM, SIAL Paris) as a source of search tasks."""
from conftest import TASK, agent_call, lead


def test_task_with_fairs_reaches_the_agent(client):
    body = dict(TASK, sources=["trade_fairs"], fairs=["anuga", "ism", "sial"])
    r = client.post("/api/leads/tasks", json=body)
    assert r.status_code == 201 and r.json()["fairs"] == ["anuga", "ism", "sial"]
    (task,) = agent_call(client, "POST", "/internal/agent/claim-tasks").json()["tasks"]
    assert task["sources"] == ["trade_fairs"] and task["fairs"] == ["anuga", "ism", "sial"]
    assert client.post("/api/leads/tasks", json=dict(body, fairs=["gulfood-fake"])).status_code == 422
    # A task saved before fairs existed (no value) still opens.
    tid = r.json()["id"]
    r = client.put(f"/api/leads/tasks/{tid}", json=dict(TASK))
    assert r.status_code == 200 and r.json()["fairs"] == []


def test_fair_exhibitor_gets_a_reason_on_the_lead(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("trade_fairs:anuga:exhibitor/bello", source="trade_fairs", evidence_url="https://www.anuga.com/exhibitor/bello/",
             snippet="Exhibitor at Anuga 2025 (Cologne) · Hall 1.2 | H007a")]})
    (c,) = client.get("/api/leads").json()["items"]
    assert "+5 trade fair exhibitor: Anuga" in c["score_reasons"]
    # The same company at SIAL too: both fairs named once.
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("trade_fairs:sial:x", source="trade_fairs", evidence_url="https://www.sialparis.com/en/exhibitors-2026/exhibitor/Bello")]})
    (c,) = client.get("/api/leads").json()["items"]
    assert "+5 trade fair exhibitor: Anuga, SIAL Paris" in c["score_reasons"]


def test_other_sources_get_no_fair_reason(client):
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [
        lead("web:1", source="web_search", evidence_url="https://www.anuga.com/some-news")]})
    (c,) = client.get("/api/leads").json()["items"]
    assert not any("trade fair" in r for r in c["score_reasons"])
