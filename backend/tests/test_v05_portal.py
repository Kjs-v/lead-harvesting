"""Version 0.5: Send to portal. Leads go to kjs-global-site as buyer records, through an outbox (portal.py)."""
import dataclasses
import json

import pytest
from conftest import agent_call, lead

from app.leads import db as leads_db
from app.leads import portal
from app.leads.auth import sign
from app.leads.config import settings

SECRET = "p" * 40


@pytest.fixture
def portal_on(monkeypatch):
    # LeadsSettings is frozen: portal.py (and the routes, through it) get a copy with the portal set up
    monkeypatch.setattr(portal, "settings", dataclasses.replace(settings, portal_url="http://portal.test",
                                                                portal_secret=SECRET))
    calls = []

    def fake(answer=None, status=200, down=False):
        def post(body: bytes):
            sent = json.loads(body)
            calls.append(sent)
            if down:
                raise OSError("connection refused")
            if answer is not None:
                return status, answer(sent) if callable(answer) else answer
            return status, {"results": [{"external_key": x["external_key"], "status": "added", "reason": "",
                                         "record_id": 100 + n} for n, x in enumerate(sent["leads"])]}
        return post

    return calls, fake


def _one(client, key="osm:1", **kw) -> int:
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead(key, **kw)]})
    name = kw.get("name", "Bello Foods Ltd")
    return next(c["id"] for c in client.get("/api/leads").json()["items"] if c["name"] == name)


def _deliver(post):
    with leads_db.get_session_factory()() as db:
        return portal.deliver_due(db, post=post)


def test_off_until_url_and_secret_are_set(client):
    cid = _one(client)
    r = client.post("/api/leads/portal/send", json={"company_ids": [cid]}).json()
    assert r["on"] is False and r["results"][str(cid)]["status"] == "waiting"  # kept: sent once it is set up
    assert client.get(f"/api/leads/{cid}").json()["portal"]["status"] == "waiting"


def test_send_maps_the_best_contact_and_marks_it_sent(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "_post", fake())
    cid = _one(client, contacts=[
        {"name": "Ada Obi", "role": "Purchasing manager", "email": "ada@bellofoods.ng", "email_badge": "verified",
         "phone": "+234 803 123 4567", "phone_badge": "likely", "whatsapp": True},
        {"email": "guess@bellofoods.ng", "email_badge": "guessed"}])
    r = client.post("/api/leads/portal/send", json={"company_ids": [cid]})
    assert r.status_code == 200 and r.json()["results"][str(cid)]["status"] == "sent"
    (call,) = calls
    (sent,) = call["leads"]
    assert sent["external_key"] == f"la:{cid}" and sent["company"] == "Bello Foods Ltd"
    assert sent["email"] == "ada@bellofoods.ng" and sent["phone"] == "+2348031234567"
    assert sent["country"] == "Nigeria" and sent["products"] == ["wafers"]
    assert "guess@" not in json.dumps(sent)  # a guessed email is never sent
    assert sent["notes"].startswith("Score ") and "Found on: https://www.bellofoods.ng/contact" in sent["notes"]
    detail = client.get(f"/api/leads/{cid}").json()
    assert detail["portal"]["status"] == "sent" and detail["portal"]["sent_at"]
    # Pressing Send again changes nothing and calls nobody
    assert client.post("/api/leads/portal/send", json={"company_ids": [cid]}).json()["results"][str(cid)]["status"] == "sent"
    assert len(calls) == 1


def test_signed_like_the_portal_expects(client, portal_on, monkeypatch):
    seen = {}

    class Answer:
        status = 200

        def read(self):
            return json.dumps({"results": []}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout):
        seen["url"], seen["headers"], seen["body"] = req.full_url, dict(req.header_items()), req.data
        return Answer()

    monkeypatch.setattr(portal.urllib.request, "urlopen", urlopen)
    status, _ = portal._post(b'{"leads": []}')
    assert status == 200 and seen["url"] == "http://portal.test" + portal.PATH
    ts = int(seen["headers"]["X-lead-agent-timestamp"])
    assert seen["headers"]["X-lead-agent-signature"] == sign(SECRET, "POST", portal.PATH, b'{"leads": []}', ts)


def test_portal_down_waits_and_is_tried_again(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "_post", fake(down=True))
    cid = _one(client)
    r = client.post("/api/leads/portal/send", json={"company_ids": [cid]}).json()
    assert r["results"][str(cid)]["status"] == "waiting"
    st = client.get(f"/api/leads/{cid}").json()["portal"]
    assert st["tries"] == 1 and "not reachable" in st["reason"]
    # Not due yet: nothing is sent
    assert _deliver(fake())["sent"] == 0
    # Its time comes: it goes
    with leads_db.get_session_factory()() as db:
        db.query(portal.PortalSend).update({"next_try_at": portal.utcnow()})
        db.commit()
    assert _deliver(fake())["sent"] == 1
    assert client.get(f"/api/leads/{cid}").json()["portal"]["status"] == "sent"


def test_gives_up_after_the_last_try(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "settings", dataclasses.replace(portal.settings, portal_max_tries=2))
    monkeypatch.setattr(portal, "_post", fake(down=True))
    cid = _one(client)
    client.post("/api/leads/portal/send", json={"company_ids": [cid]})
    with leads_db.get_session_factory()() as db:
        db.query(portal.PortalSend).update({"next_try_at": portal.utcnow()})
        db.commit()
    _deliver(fake(down=True))
    assert client.get(f"/api/leads/{cid}").json()["portal"]["status"] == "failed"
    # Send again: queued afresh
    monkeypatch.setattr(portal, "_post", fake())
    assert client.post("/api/leads/portal/send", json={"company_ids": [cid]}).json()["results"][str(cid)]["status"] == "sent"


def test_duplicate_and_refused_answers(client, portal_on, monkeypatch):
    calls, fake = portal_on
    a = _one(client, "osm:a")
    b = _one(client, "osm:b", name="Other Foods", website="https://other.example/",
             contacts=[{"email": "info@other.example", "email_badge": "verified"}])

    def answer(sent):
        out = []
        for x in sent["leads"]:
            if x["company"] == "Bello Foods Ltd":
                out.append({"external_key": x["external_key"], "status": "duplicate", "reason": "already imported"})
            else:
                out.append({"external_key": x["external_key"], "status": "refused", "reason": "unknown category 'x'"})
        return {"results": out}

    monkeypatch.setattr(portal, "_post", fake(answer=answer))
    r = client.post("/api/leads/portal/send", json={"company_ids": [a, b]}).json()["results"]
    assert r[str(a)] == {"status": "duplicate", "reason": "already imported"}
    assert r[str(b)] == {"status": "refused", "reason": "unknown category 'x'"}
    assert len(calls) == 1 and len(calls[0]["leads"]) == 2  # one call for both


def test_a_refused_call_waits_with_the_portals_message(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "_post", fake(answer={"code": "bad_signature", "message": "Missing or wrong signature."},
                                              status=401))
    cid = _one(client)
    r = client.post("/api/leads/portal/send", json={"company_ids": [cid]}).json()
    assert r["results"][str(cid)] == {"status": "waiting", "reason": "Missing or wrong signature."}


def test_only_leads_that_can_be_called_are_sent(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "_post", fake())
    no_contact = _one(client, "osm:n", name="Nobody Ltd", website="https://nobody.example/",
                      contacts=[{"email": "x@nobody.example", "email_badge": "guessed"}])
    opted = _one(client, "osm:o", name="Opted Ltd", website="https://opted.example/",
                 contacts=[{"email": "a@opted.example", "email_badge": "verified"}])
    client.patch(f"/api/leads/{opted}", json={"status": "opted_out"})
    r = client.post("/api/leads/portal/send", json={"company_ids": [no_contact, opted, 999999]}).json()["results"]
    assert r[str(no_contact)]["status"] == "not_sent" and r[str(no_contact)]["reason"] == "no usable email or phone"
    assert r[str(opted)]["reason"] == "the buyer opted out"
    assert r["999999"]["reason"] == "lead not found"
    assert calls == []


def test_needs_a_login(client):
    r = client.post("/api/leads/portal/send", json={"company_ids": [1]}, headers={"Authorization": ""})
    assert r.status_code == 401
    assert client.get("/api/leads/portal/state?ids=1", headers={"Authorization": ""}).status_code == 401


def test_state_for_many_leads(client, portal_on, monkeypatch):
    calls, fake = portal_on
    monkeypatch.setattr(portal, "_post", fake())
    a = _one(client, "osm:a")
    b = _one(client, "osm:b", name="Other Foods", website="https://other.example/",
             contacts=[{"email": "info@other.example", "email_badge": "verified"}])
    client.post("/api/leads/portal/send", json={"company_ids": [a]})
    items = client.get(f"/api/leads/portal/state?ids={a},{b}").json()["items"]
    assert items[str(a)]["status"] == "sent" and str(b) not in items
    assert client.get("/api/leads/portal/state?ids=a,b").status_code == 422
