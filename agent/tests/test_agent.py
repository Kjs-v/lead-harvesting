import asyncio
import sys
from pathlib import Path

import httpx
import pytest
import respx

from kjs_agent.config import AgentConfig
from kjs_agent.connectors.base import Finding
from kjs_agent.connectors.directory import blocks_from_text
from kjs_agent.connectors.osm import build_query, parse_elements
from kjs_agent.connectors.searxng import build_queries
from kjs_agent.fetch import Fetcher
from kjs_agent.pipeline.classify import classify
from kjs_agent.pipeline.extract import company_name_from, find_emails, parse_html, pick_subpages, whatsapp_number
from kjs_agent.pipeline.run import enrich, run_task
from kjs_agent.safety.url_guard import BlockedURL, check_url
from kjs_agent.store import Store

HOME = """<html><head><title>Bello Foods | Importers of Biscuits & Wafers</title>
<meta property="og:site_name" content="Bello Foods Ltd"><meta name="description" content="Leading importer and distributor of wafers in Lagos">
</head><body><nav><a href="/contact-us">Contact</a><a href="/about">About us</a><a href="/blog/post-1">Blog</a>
<a href="https://other-site.com/contact">Partner</a></nav>
<p>We import wafers, biscuits and chocolate for Nigeria.</p>
<a href="https://www.linkedin.com/company/bello-foods">LinkedIn</a><a href="https://wa.me/2348031294537">WhatsApp</a>
<img src="logo@2x.png"><script>var x="hidden@tracker.com"</script></body></html>"""
CONTACT = """<html><body><h1>Contact</h1><p>Email: sales [at] bellofoods [dot] ng</p>
<a href="mailto:Ade.Bello@BelloFoods.ng?subject=hi">Write to Ade</a>
<a class="__cf_email__" data-cfemail="422b2c242d0220272e2e2d2d2c276c2c25">[email protected]</a>
<p>Tel: 0803 129 4537, Office +234 1 271 0000</p><a href="tel:+2348039998888">Call</a>
<form><input name="n"><textarea name="m"></textarea></form></body></html>"""


def test_extract_contacts():
    ex = parse_html(CONTACT, "https://bellofoods.ng/contact-us", "NG")
    assert {"sales@bellofoods.ng", "ade.bello@bellofoods.ng", "info@belloone.ng"} <= ex.emails
    assert {"+2348031294537", "+2348039998888"} <= ex.phones
    assert ex.has_contact_form


def test_extract_home_links_and_name():
    ex = parse_html(HOME, "https://bellofoods.ng/", "NG")
    assert ex.whatsapp == {"+2348031294537"}
    assert ex.socials == {"linkedin": "https://www.linkedin.com/company/bello-foods"}
    assert "hidden@tracker.com" not in ex.emails and not any("2x" in e for e in ex.emails)
    assert pick_subpages(ex, 5) == ["https://bellofoods.ng/contact-us", "https://bellofoods.ng/about"]
    assert company_name_from(ex) == "Bello Foods Ltd"
    assert whatsapp_number("https://api.whatsapp.com/send?phone=971501294537") == "+971501294537"


def test_find_emails_filters_junk():
    assert find_emails("x@example.com icon@2x.png a1b2c3d4e5f60718293a4b5c@sentry.io real.person@acme.co.ke") == {"real.person@acme.co.ke"}


def test_classify_multilingual_and_boundaries():
    t = {"products": ["wafers"], "buyer_types": ["importer"]}
    c = classify("Importateur de gaufrettes et biscuits à Abidjan", t)
    assert c.matches and c.buyer_type == "importer" and {"wafers", "biscuits"} <= set(c.products) and c.units == ["unit2"]
    assert not classify("This is important information about cars", t).matches
    assert classify("This is important", {"products": []}).buyer_type is None  # "import" must not match "important"
    assert not classify("wafer distributor", {"products": ["wafers"], "exclude_keywords": ["distributor"]}).matches
    assert classify("Arabic: مستورد بسكويت", {"products": ["biscuits"]}).buyer_type == "importer"


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://10.0.0.5/x", "http://[::1]/", "http://localhost/", "ftp://example.com/",
                                 "http://user:pw@example.com/", "http://example.com:8080/", "https://www.linkedin.com/company/x",
                                 "http://169.254.169.254/latest/meta-data"])
def test_url_guard_blocks(url):
    with pytest.raises(BlockedURL):
        asyncio.run(check_url(url))


def test_url_guard_allows_public_ip():
    asyncio.run(check_url("http://93.184.215.14/"))


async def _allow(url):
    return None


@respx.mock
async def test_fetcher_respects_robots_and_redirect_guard():
    cfg = AgentConfig(per_domain_delay=0)
    respx.get("https://shop.example/robots.txt").respond(200, text="User-agent: *\nDisallow: /private")
    respx.get("https://shop.example/ok").respond(200, html="<p>hi</p>", headers={"content-type": "text/html; charset=utf-8"})
    respx.get("https://shop.example/private/x").respond(200, html="secret")
    respx.get("https://shop.example/jump").respond(302, headers={"location": "http://127.0.0.1/admin"})

    async def guard(url):
        if "127.0.0.1" in url:
            raise BlockedURL("private")

    f = Fetcher(cfg, guard=guard)
    assert (await f.get("https://shop.example/ok")).text == "<p>hi</p>"
    assert await f.get("https://shop.example/private/x") is None
    assert await f.get("https://shop.example/jump") is None
    assert f.stats["robots_blocked"] == 1 and f.stats["blocked"] == 2
    await f.close()


@respx.mock
async def test_fetcher_size_limit():
    cfg = AgentConfig(per_domain_delay=0)
    cfg.max_page_bytes = 1000
    respx.get("https://big.example/robots.txt").respond(404)
    respx.get("https://big.example/").respond(200, content=b"x" * 5000)
    f = Fetcher(cfg, guard=_allow)
    assert await f.get("https://big.example/") is None
    await f.close()


def test_osm_parse_and_query():
    q = build_query({"osm_type": "relation", "osm_id": 1, "boundingbox": ["0", "1", "0", "1"]}, [("shop", "wholesale")])
    assert "area(3600000001)" in q and 'nwr["shop"="wholesale"]["name"](area.a);' in q
    fs = parse_elements([{"type": "node", "id": 7, "tags": {"name": "Kano Wholesale", "shop": "wholesale", "website": "kano.example",
                                                            "phone": "+234 803 129 4537;+234 803 768 4351"}},
                         {"type": "node", "id": 8, "tags": {"shop": "wholesale"}}], "ng", "Kano")
    assert len(fs) == 1 and fs[0].website == "http://kano.example" and fs[0].country == "NG" and len(fs[0].phones) == 2
    assert fs[0].buyer_hint == "wholesaler"


def test_search_queries_multilingual():
    qs = build_queries({"products": ["wafers"], "countries": ["NG", "CI"], "languages": ["en", "fr"]}, 8)
    assert "wafers importer Nigeria" in qs and "importateur wafers Côte d'Ivoire" in qs and len(qs) == 8


def test_directory_blocks():
    text = """1. Bello Foods Ltd
Importers of confectionery
Tel: +234 803 129 4537  Email: info@bellofoods.ng  www.bellofoods.ng

2. Accra Sweets
P.O. Box 1, Accra
Phone +233 24 129 4537

Some heading without contacts"""
    fs = blocks_from_text(text, "https://embassy.example/importers.pdf", None)
    assert [f.name for f in fs] == ["Bello Foods Ltd", "Accra Sweets"]
    assert fs[0].emails == ["info@bellofoods.ng"] and fs[0].website == "http://www.bellofoods.ng"


class FakeVerifier:
    async def domain_accepts_mail(self, d):
        return True

    async def email_badge(self, e, company_domain, seen):
        return "likely" if company_domain and e.endswith(company_domain) else "unconfirmed"

    @staticmethod
    def phone_info(p):
        from kjs_agent.pipeline.verify import Verifier
        return Verifier.phone_info(p)

    @staticmethod
    def phone_badge(wa, own, n):
        return "likely" if wa else "unconfirmed"


class FakeAI:
    available = False


class Ctx:
    def __init__(self, fetcher):
        self.cfg = AgentConfig(per_domain_delay=0)
        self.fetcher = fetcher
        self.verifier = FakeVerifier()
        self.ai = FakeAI()
        self.store = Store(":memory:")

    def log(self, m):
        pass


@respx.mock
async def test_enrich_end_to_end():
    respx.get("https://bellofoods.ng/robots.txt").respond(404)
    respx.get("https://bellofoods.ng/").respond(200, html=HOME)
    respx.get("https://bellofoods.ng/contact-us").respond(200, html=CONTACT)
    respx.get("https://bellofoods.ng/about").respond(200, html="<p>Founded 1999. Ade Bello, Purchase Manager.</p>")
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    task = {"id": 1, "products": ["wafers"], "buyer_types": ["importer"], "countries": ["NG"]}
    f = Finding(source="web_search", external_id="bellofoods.ng", name="Bello Foods | Importers", website="https://bellofoods.ng/",
                url="https://search.example/result")
    lead = await enrich(f, task, ctx)
    assert lead["name"] == "Bello Foods Ltd" and lead["country"] == "NG" and lead["buyer_type"] == "importer"
    assert "wafers" in lead["products"] and lead["units"] == ["unit2"]
    emails = {c["email"]: c["email_badge"] for c in lead["contacts"] if c.get("email")}
    assert emails["sales@bellofoods.ng"] == "likely" and emails["info@belloone.ng"] == "unconfirmed"
    wa = [c for c in lead["contacts"] if c.get("whatsapp")]
    assert wa and wa[0]["phone"] == "+2348031294537" and wa[0]["phone_badge"] == "likely"
    assert lead["contact_form_url"] == "https://bellofoods.ng/contact-us"
    assert lead["social_links"] == {"linkedin": "https://www.linkedin.com/company/bello-foods"}
    await ctx.fetcher.close()


@respx.mock
async def test_web_result_not_matching_is_dropped():
    respx.get("https://cars.example/robots.txt").respond(404)
    respx.get("https://cars.example/").respond(200, html="<title>Cars</title><p>We sell cars and important parts</p>")
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    f = Finding(source="web_search", external_id="cars.example", name="Cars", website="https://cars.example/")
    assert await enrich(f, {"id": 1, "products": ["wafers"]}, ctx) is None
    await ctx.fetcher.close()


async def test_run_task_handles_failing_source_and_blocklist(monkeypatch):
    from kjs_agent.pipeline import run as run_mod

    class Boom:
        name = "boom"

        async def find(self, task, ctx):
            raise RuntimeError("source down")

    class Two:
        name = "two"

        async def find(self, task, ctx):
            return [Finding(source="two", external_id="1", name="Nestle SA", emails=["a@nestle.com"]),
                    Finding(source="two", external_id="2", name="Accra Sweets", phones=["+233 24 129 4537"], country="GH")]

    monkeypatch.setattr(run_mod, "CONNECTORS", {"boom": Boom(), "two": Two()})
    ctx = Ctx(None)
    res = await run_task({"id": 5, "sources": ["boom", "two"], "products": []}, ctx, blocked_names={"nestle"})
    assert [r.status for r in res.reports] == ["failed", "ok"] and "source down" in res.reports[0].error
    assert [l["name"] for l in res.leads] == ["Accra Sweets"]
    assert res.leads[0]["contacts"][0]["phone"] == "+233241294537"
    # Second run within 30 days skips already processed companies
    assert (await run_task({"id": 5, "sources": ["two"], "products": []}, ctx, blocked_names={"nestle"})).leads == []


def test_signature_matches_website():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.leads.auth import sign as site_sign
    from kjs_agent.client import sign
    assert sign("k" * 40, "post", "/internal/agent/leads", b"{}", 123) == site_sign("k" * 40, "POST", "/internal/agent/leads", b"{}", 123)


def test_placeholder_emails_dropped():
    assert find_emails("name@server.com your@email.com john.doe@acme.com ok@acme.com") == {"ok@acme.com"}


@respx.mock
async def test_api_retries_busy_server(monkeypatch):
    import kjs_agent.fetch as fetch_mod

    async def no_sleep(_):
        return None

    monkeypatch.setattr(fetch_mod.asyncio, "sleep", no_sleep)
    route = respx.post("https://overpass.example/api").mock(side_effect=[httpx.Response(502), httpx.Response(200, json={"elements": []})])
    f = Fetcher(AgentConfig(per_domain_delay=0), guard=_allow)
    r = await f.api("POST", "https://overpass.example/api", delay=0)
    assert r.json() == {"elements": []} and route.call_count == 2
    await f.close()


def test_fake_demo_numbers_dropped():
    from kjs_agent.pipeline.extract import looks_fake, to_e164
    for n in ["8101234567", "8123456789", "8145678901", "8156789012", "8000000000", "9876543210"]:
        assert looks_fake(n), n
    assert not looks_fake("8031234567".replace("1234567", "1294537"))
    assert to_e164("+2348123456789", None) is None and to_e164("+2348157794433", None) == "+2348157794433"
    assert whatsapp_number("https://wa.me/2348101234567") is None
