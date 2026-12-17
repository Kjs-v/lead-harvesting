"""Version 0.3: fixes for problems left open in 0.2 / 0.2.1."""
import sqlite3

import httpx

from kjs_agent.main import flush_outbox
from kjs_agent.store import SET_ASIDE, Store
from tests.test_agent import Ctx


def _status_error(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://site/internal/agent/leads")
    return httpx.HTTPStatusError("x", request=req, response=httpx.Response(code, request=req))


class Site:
    def __init__(self):
        self.error: Exception | None = None
        self.bad: set[str] = set()   # names the website refuses (422)
        self.calls: list[list[str]] = []

    async def send_leads(self, leads):
        if self.error:
            raise self.error
        self.calls.append([l["name"] for l in leads])
        if any(l["name"] in self.bad for l in leads):
            raise _status_error(422)
        return {l["external_key"]: "added" for l in leads}


def _leads(*names):
    return [{"external_key": f"k:{n}", "name": n} for n in names]


async def test_long_outage_loses_no_leads():
    ctx, site = Ctx(None), Site()
    ctx.store.outbox_add(_leads("A", "B"))
    site.error = httpx.ConnectError("down")
    for _ in range(60):  # an hour of failed tries, one a minute
        assert await flush_outbox(ctx, site) == ({}, False)
    site.error = _status_error(503)  # website restarting
    assert (await flush_outbox(ctx, site))[1] is False
    assert ctx.store.outbox_size() == 2
    site.error = None
    results, ok = await flush_outbox(ctx, site)
    assert ok and results == {"k:A": "added", "k:B": "added"} and ctx.store.outbox_size() == 0


async def test_one_refused_lead_does_not_block_the_others():
    ctx, site = Ctx(None), Site()
    ctx.store.outbox_add(_leads("A", "Bad", "C"))
    site.bad = {"Bad"}
    results, ok = await flush_outbox(ctx, site)
    assert ok and results["k:A"] == results["k:C"] == "added" and results["k:Bad"] == "error: refused (422)"
    assert site.calls == [["A", "Bad", "C"], ["A"], ["Bad"], ["C"]]
    assert ctx.store.outbox_size() == 0 and ctx.store.outbox_refused() == 1
    assert await flush_outbox(ctx, site) == ({}, True)  # the refused lead is not sent again


async def test_website_down_in_the_middle_of_one_by_one_sending_keeps_the_rest():
    ctx, site = Ctx(None), Site()
    ctx.store.outbox_add(_leads("Bad", "B"))
    site.bad = {"Bad"}

    calls = 0
    real = site.send_leads

    async def flaky(leads):
        nonlocal calls
        calls += 1
        if calls == 3:  # the website goes down before B is sent on its own
            raise httpx.ConnectError("down")
        return await real(leads)

    site.send_leads = flaky
    assert (await flush_outbox(ctx, site))[1] is False
    assert ctx.store.outbox_size() == 1 and ctx.store.outbox_refused() == 1


def test_leads_given_up_by_old_versions_are_sent_again(tmp_path):
    path = str(tmp_path / "agent.db")
    Store(path).outbox_add(_leads("Old"))
    db = sqlite3.connect(path)
    db.execute("UPDATE outbox SET attempts = 20")  # given up by 0.2.1 after a website outage
    db.execute("INSERT INTO outbox(payload, attempts, created) VALUES('{}', ?, 0)", (SET_ASIDE,))
    db.commit()
    db.close()
    store = Store(path)  # 0.3 starts
    assert store.outbox_size() == 1 and store.outbox_refused() == 1
    assert [p["name"] for _, p in store.outbox_take()] == ["Old"]


async def test_malformed_port_is_blocked_not_a_crash():
    import pytest

    from kjs_agent.config import AgentConfig
    from kjs_agent.connectors.base import Finding
    from kjs_agent.fetch import Fetcher
    from kjs_agent.pipeline.run import enrich
    from kjs_agent.safety.url_guard import BlockedURL, check_url

    for url in ("http://shop.example:abc/", "http://shop.example:99999/", "http://[bad/"):
        with pytest.raises(BlockedURL):
            await check_url(url)
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0)))
    f = Finding(source="osm", external_id="1", name="Corner Shop", website="http://shop.example:abc/", phones=["+61 2 9374 4000"])
    lead = await enrich(f, {"id": 1, "products": []}, ctx)  # no exception: the shop is kept with its map phone
    assert lead and lead["contacts"][0]["phone"] == "+61293744000"  # the real phone before a guessed info@
    assert lead["contacts"][-1]["email_badge"] == "guessed"
    await ctx.fetcher.close()


async def test_lead_that_keeps_breaking_the_website_is_set_aside_without_blocking_the_rest():
    from kjs_agent.main import SERVER_FAIL_LIMIT

    ctx, site = Ctx(None), Site()
    real = site.send_leads

    async def breaks_on_poison(leads):
        if any(l["name"] == "Poison" for l in leads):
            site.calls.append([l["name"] for l in leads])
            raise _status_error(500)
        return await real(leads)

    site.send_leads = breaks_on_poison
    ctx.store.outbox_add(_leads("Poison", "B"))
    results, ok = await flush_outbox(ctx, site)
    assert ok and results == {"k:B": "added"}          # B is not held back by the broken lead
    assert ctx.store.outbox_size() == 1                 # the broken one waits for the next round
    for _ in range(SERVER_FAIL_LIMIT - 2):
        ctx.store.outbox_add(_leads("C"))
        assert (await flush_outbox(ctx, site))[0] == {"k:C": "added"}
    ctx.store.outbox_add(_leads("D"))
    results, ok = await flush_outbox(ctx, site)
    assert results == {"k:D": "added", "k:Poison": "error: website kept failing on this lead"}
    assert ctx.store.outbox_size() == 0 and ctx.store.outbox_refused() == 1


async def test_server_error_on_every_lead_counts_nothing():
    ctx, site = Ctx(None), Site()
    ctx.store.outbox_add(_leads("A", "B"))
    site.error = _status_error(502)
    for _ in range(30):
        assert (await flush_outbox(ctx, site))[1] is False
    site.error = None
    assert (await flush_outbox(ctx, site)) == ({"k:A": "added", "k:B": "added"}, True)
