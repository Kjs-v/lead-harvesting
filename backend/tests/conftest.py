import json
import os
import time

os.environ["LEADS_ADMIN_TOKEN"] = "test-admin-token"
os.environ["LEADS_AGENT_SECRET"] = "s" * 40
os.environ["LEADS_DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.leads import db as leads_db
from app.leads.auth import sign
from app.leads.db import Base


@pytest.fixture
def client():
    from sqlalchemy import create_engine, event
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    leads_db.configure(sessionmaker(engine, expire_on_commit=False))
    from app.main import app
    with TestClient(app) as c:
        c.headers["Authorization"] = "Bearer test-admin-token"
        yield c
    Base.metadata.drop_all(engine)


def agent_call(client, method: str, path: str, body=None, secret="s" * 40, ts=None):
    raw = json.dumps(body).encode() if body is not None else b""
    ts = ts or int(time.time())
    headers = {"X-Agent-Timestamp": str(ts), "X-Agent-Signature": sign(secret, method, path, raw, ts),
               "Content-Type": "application/json", "Authorization": ""}
    return client.request(method, path, content=raw, headers=headers)


TASK = {"name": "Wafer importers Nigeria", "products": ["wafers", "biscuits"], "units": ["unit2"], "countries": ["NG"],
        "locations": ["Lagos, Nigeria"], "sources": ["osm", "web_search"], "min_score": 40}


def lead(key, **kw):
    base = {"external_key": key, "source": "osm", "name": "Bello Foods Ltd", "website": "https://www.bellofoods.ng/",
            "country": "NG", "products": ["wafers"], "units": ["unit2"], "buyer_type": "importer",
            "contacts": [{"email": "sales@bellofoods.ng", "email_badge": "likely",
                          "phone": "+234 803 123 4567", "phone_badge": "likely", "whatsapp": True}],
            "evidence_url": "https://www.bellofoods.ng/contact"}
    base.update(kw)
    return base
