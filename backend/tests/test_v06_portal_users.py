"""Version 0.6: the KJS portal works the lead platform for its logged-in people (auth.py, signed "portal-user" calls)."""
import dataclasses
import json
import time

import pytest
from conftest import TASK, agent_call, lead

from app.leads import auth
from app.leads.auth import sign, sign_as
from app.leads.config import settings

SECRET = "p" * 40


@pytest.fixture
def linked(monkeypatch):
    monkeypatch.setattr(auth, "settings", dataclasses.replace(settings, portal_secret=SECRET))


def as_portal(client, method, path, body=None, user="kjs:7", role="sales", secret=SECRET, ts=None, sign_path=None):
    raw = json.dumps(body).encode() if body is not None else b""
    ts = ts or int(time.time())
    headers = {"X-Portal-Timestamp": str(ts), "X-Portal-User": user, "X-Portal-Role": role,
               "X-Portal-Signature": sign_as(secret, method, sign_path or path, raw, ts, user, role),
               "Content-Type": "application/json", "Authorization": ""}
    return client.request(method, path, content=raw, headers=headers)


def _lead_id(client) -> int:
    agent_call(client, "POST", "/internal/agent/leads", {"leads": [lead("osm:1")]})
    return client.get("/api/leads").json()["items"][0]["id"]


def test_a_portal_user_reads_and_writes_as_themselves(client, linked):
    cid = _lead_id(client)
    assert as_portal(client, "GET", "/api/leads").json()["total"] == 1
    assert as_portal(client, "GET", "/api/leads?min_score=0").status_code == 200  # the query is signed too
    r = as_portal(client, "POST", f"/api/leads/{cid}/activities", {"type": "note", "body": "Called, wants a price list"})
    assert r.status_code == 200
    note = next(a for a in r.json()["activities"] if a["body"] == "Called, wants a price list")
    assert note["user_id"] == "kjs:7"  # the note is theirs, not "admin"


def test_sales_cannot_do_manager_things_through_the_portal(client, linked):
    assert as_portal(client, "POST", "/api/leads/tasks", TASK).status_code == 403
    assert as_portal(client, "POST", "/api/leads/blocklist", {"type": "domain", "value": "x.example"}).status_code == 403
    assert as_portal(client, "POST", "/api/leads/tasks", TASK, role="manager").status_code == 201


def test_sales_see_only_their_own_and_unassigned_leads(client, linked):
    cid = _lead_id(client)
    client.patch(f"/api/leads/{cid}", json={"assigned_to": "kjs:99"})  # admin gives it to someone else
    assert as_portal(client, "GET", "/api/leads").json()["total"] == 0
    assert as_portal(client, "GET", "/api/leads", user="kjs:99").json()["total"] == 1
    assert as_portal(client, "GET", "/api/leads", role="manager").json()["total"] == 1


@pytest.mark.parametrize("change", ["secret", "user", "role", "body", "path", "old", "bad_user", "bad_role", "agent"])
def test_a_forged_or_changed_portal_call_is_refused(client, linked, change):
    body = {"type": "note", "body": "hello"}
    cid = _lead_id(client)
    path = f"/api/leads/{cid}/activities"
    raw = json.dumps(body).encode()
    ts = int(time.time())
    h = {"X-Portal-Timestamp": str(ts), "X-Portal-User": "kjs:7", "X-Portal-Role": "sales",
         "X-Portal-Signature": sign_as(SECRET, "POST", path, raw, ts, "kjs:7", "sales"),
         "Content-Type": "application/json", "Authorization": ""}
    if change == "secret":
        h["X-Portal-Signature"] = sign_as("q" * 40, "POST", path, raw, ts, "kjs:7", "sales")
    elif change == "user":
        h["X-Portal-User"] = "kjs:8"  # signed for kjs:7
    elif change == "role":
        h["X-Portal-Role"] = "manager"  # signed as sales
    elif change == "body":
        raw = json.dumps({"type": "note", "body": "changed"}).encode()
    elif change == "path":
        path = f"/api/leads/{cid}/review?approve=true"
    elif change == "old":
        old = ts - 3600
        h["X-Portal-Timestamp"] = str(old)
        h["X-Portal-Signature"] = sign_as(SECRET, "POST", path, raw, old, "kjs:7", "sales")
    elif change == "bad_user":
        h["X-Portal-User"] = "admin"
        h["X-Portal-Signature"] = sign_as(SECRET, "POST", path, raw, ts, "admin", "sales")
    elif change == "bad_role":
        h["X-Portal-Role"] = "owner"
        h["X-Portal-Signature"] = sign_as(SECRET, "POST", path, raw, ts, "kjs:7", "owner")
    elif change == "agent":  # the agent's or Send-to-portal's kind of signature is not a person's
        h["X-Portal-Signature"] = sign(SECRET, "POST", path, raw, ts)
    assert client.request("POST", path, content=raw, headers=h).status_code == 401


def test_closed_until_the_secret_is_set(client):
    assert len(auth.settings.portal_secret) < 32  # tests run without it
    assert as_portal(client, "GET", "/api/leads").status_code == 503


def test_the_admin_token_still_works_for_the_old_pages(client, linked):
    assert client.get("/api/leads").status_code == 200
    assert client.get("/api/leads", headers={"Authorization": "Bearer wrong"}).status_code == 401
