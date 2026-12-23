"""Version 0.5: fair contacts. People met at a fair (badge scans, business cards) who agreed to be contacted."""
from app.leads.auth import StaffUser, require_staff

CSV = """Company,First name,Last name,Job title,Email,Mobile,Country,Consent
Gulf Sweets Trading LLC,Omar,Haddad,Purchasing Manager,omar@gulfsweets.example,+971 50 123 4567,United Arab Emirates,Yes
No Consent Foods,Sara,Ali,Buyer,sara@noconsent.example,,Saudi Arabia,no
Empty Contact Co,Ali,Khan,Owner,,,Oman,yes
"""


def _send(client, csv=CSV, fair="Gulfood 2027", method="badge_scan"):
    return client.post("/api/leads/fair-contacts", json={"fair": fair, "method": method, "csv": csv})


def test_only_consenting_rows_become_leads(client):
    r = _send(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["added"] == 1 and body["skipped_count"] == 2
    assert {s["reason"] for s in body["skipped"]} == {"no consent to be contacted", "no email or phone"}
    (c,) = client.get("/api/leads").json()["items"]
    assert c["name"] == "Gulf Sweets Trading LLC" and c["country"] == "AE"
    assert "+10 met at a trade fair: Gulfood 2027" in c["score_reasons"]
    (p,) = c["contacts"]
    assert p["name"] == "Omar Haddad" and p["department"] == "purchasing" and p["phone_e164"] == "+971501234567"
    detail = client.get(f"/api/leads/{c['id']}").json()
    notes = [a["body"] for a in detail["activities"] if a["type"] == "note"]
    assert any("Consent to be contacted: given at Gulfood 2027 (badge scan at our stand)" in n for n in notes)
    # Nothing of the person who said no was kept
    assert "noconsent" not in client.get("/api/leads/export.csv").text


def test_the_same_file_twice_adds_nothing(client):
    _send(client)
    again = _send(client).json()
    assert again["added"] == 0 and {"row": 2, "reason": "already imported"} in again["skipped"]
    assert client.get("/api/leads").json()["total"] == 1


def test_a_file_without_consent_or_company_column_is_refused(client):
    r = _send(client, csv="Company,Email\nX,a@x.example\n")
    assert r.status_code == 422 and "Consent" in r.json()["detail"]
    r = _send(client, csv="Name,Email,Consent\nX,a@x.example,yes\n")
    assert r.status_code == 422 and "Company" in r.json()["detail"]


def test_an_opted_out_buyer_is_not_brought_back(client):
    _send(client)
    (c,) = client.get("/api/leads").json()["items"]
    client.delete(f"/api/leads/{c['id']}?opt_out=true")
    again = _send(client, fair="Gulfood 2028").json()
    assert again["added"] == 0 and {"row": 2, "reason": "opted out earlier"} in again["skipped"]


def test_managers_only(client):
    from app.main import app
    app.dependency_overrides[require_staff] = lambda: StaffUser(id="priya", role="sales")
    try:
        assert _send(client).status_code == 403
    finally:
        app.dependency_overrides.clear()
    assert client.post("/api/leads/fair-contacts", json={"fair": "X fair", "csv": CSV},
                       headers={"Authorization": ""}).status_code == 401
