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


class FakeRenderer:
    """Stands in for the headless browser: returns 'rendered' HTML for known URLs and records what was opened."""
    def __init__(self, pages):
        self.pages, self.opened = pages, []

    async def render(self, url):
        from kjs_agent.fetch import Page
        self.opened.append(url)
        html = self.pages.get(url)
        return Page(url=url, status=200, content_type="text/html", body=html.encode()) if html else None


JS_HOME = """<html><head><title>Sydney Coffee Traders</title></head><body><div id="root"></div>
<script src="/app.js"></script></body></html>"""


@respx.mock
async def test_browser_fallback_reads_javascript_site():
    respx.get("https://jscoffee.example/robots.txt").respond(404)
    respx.get("https://jscoffee.example/").respond(200, html=JS_HOME)
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    ctx.renderer = FakeRenderer({
        "https://jscoffee.example/": '<title>Sydney Coffee Traders</title><p>Importer of instant coffee powder</p>'
                                      '<a href="/contact">Contact</a>',
        "https://jscoffee.example/contact": '<p>Purchasing: buying@jscoffee.example, +61 2 9374 4000</p>',
    })
    task = {"id": 1, "products": ["instant coffee"], "buyer_types": ["importer"], "countries": ["AU"]}
    f = Finding(source="web_search", external_id="jscoffee.example", name="Sydney Coffee", website="https://jscoffee.example/")
    lead = await enrich(f, task, ctx)
    assert ctx.renderer.opened == ["https://jscoffee.example/", "https://jscoffee.example/contact"]
    assert lead and "buying@jscoffee.example" in {c.get("email") for c in lead["contacts"]}
    assert "+61293744000" in {c.get("phone") for c in lead["contacts"]}
    await ctx.fetcher.close()


@respx.mock
async def test_browser_not_used_when_plain_read_finds_contacts():
    respx.get("https://bellofoods.ng/robots.txt").respond(404)
    respx.get("https://bellofoods.ng/").respond(200, html=HOME)
    respx.get("https://bellofoods.ng/contact-us").respond(200, html=CONTACT)
    respx.get("https://bellofoods.ng/about").respond(200, html="<p>About</p>")
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    ctx.renderer = FakeRenderer({})
    f = Finding(source="web_search", external_id="bellofoods.ng", name="Bello", website="https://bellofoods.ng/")
    await enrich(f, {"id": 1, "products": ["wafers"], "countries": ["NG"]}, ctx)
    assert ctx.renderer.opened == []
    await ctx.fetcher.close()


async def test_renderer_without_playwright_turns_itself_off(monkeypatch):
    import builtins
    from kjs_agent.browser import Renderer
    real_import = builtins.__import__

    def no_playwright(name, *a, **k):
        if name.startswith("playwright"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    r = Renderer(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    assert await r.render("https://example.org/") is None and "not installed" in r.disabled_reason
    await r.fetcher.close()


async def test_leads_are_sent_as_soon_as_ready_and_kept_if_website_down(monkeypatch):
    from kjs_agent.main import LiveSender
    from kjs_agent.pipeline import run as run_mod

    class Src:
        name = "src"

        async def find(self, task, ctx):
            return [Finding(source="src", external_id=str(i), name=f"Buyer {i}", phones=[f"+23324129453{i}"], country="GH")
                    for i in range(3)]

    class Site:
        def __init__(self):
            self.calls, self.down = [], False

        async def send_leads(self, leads):
            if self.down:
                raise ConnectionError("website down")
            self.calls.append([l["name"] for l in leads])
            return {l["external_key"]: "added" for l in leads}

    monkeypatch.setattr(run_mod, "CONNECTORS", {"src": Src()})
    ctx, site = Ctx(None), Site()
    sender = LiveSender(ctx, site)
    res = await run_task({"id": 1, "sources": ["src"], "products": []}, ctx, on_lead=sender.add)
    assert len(res.leads) == 3
    assert len(site.calls) == 3 and all(len(c) == 1 for c in site.calls)  # one send per lead, during the run
    assert set(sender.outcomes.values()) == {"added"} and ctx.store.outbox_size() == 0

    # Website down: leads wait in the outbox, no retry storm, and go out on the forced end-of-run send.
    ctx2, site2 = Ctx(None), Site()
    site2.down = True
    sender2 = LiveSender(ctx2, site2)
    await run_task({"id": 2, "sources": ["src"], "products": []}, ctx2, on_lead=sender2.add)
    assert ctx2.store.outbox_size() == 3 and site2.calls == []
    site2.down = False
    await sender2.flush(force=True)
    assert ctx2.store.outbox_size() == 0 and site2.calls == [["Buyer 0", "Buyer 1", "Buyer 2"]]


async def test_browser_crash_does_not_lose_leads_and_turns_off_after_repeats(monkeypatch):
    from kjs_agent.browser import MAX_CRASHES, Renderer

    class DeadBrowser:
        def is_connected(self):
            return False

        async def new_context(self, **kw):
            raise RuntimeError("Target page, context or browser has been closed")

    r = Renderer(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    r._browser = DeadBrowser()

    async def started():
        return r.disabled_reason is None
    monkeypatch.setattr(r, "_ensure", started)
    for _ in range(MAX_CRASHES):
        assert await r.render("https://example.org/") is None  # no exception escapes, so the lead is kept
    assert "crashed" in r.disabled_reason
    await r.fetcher.close()


async def test_slow_website_does_not_hold_up_workers(monkeypatch):
    import time as _time
    from kjs_agent.main import LiveSender
    from kjs_agent.pipeline import run as run_mod

    class Src:
        name = "src"

        async def find(self, task, ctx):
            return [Finding(source="src", external_id=str(i), name=f"Buyer {i}", phones=[f"+23324129453{i}"], country="GH")
                    for i in range(4)]

    class SlowSite:
        sent = 0

        async def send_leads(self, leads):
            await asyncio.sleep(0.3)
            SlowSite.sent += len(leads)
            return {l["external_key"]: "added" for l in leads}

    monkeypatch.setattr(run_mod, "CONNECTORS", {"src": Src()})
    ctx = Ctx(None)
    ctx.cfg.concurrency = 1
    sender = LiveSender(ctx, SlowSite())
    t = _time.monotonic()
    await run_task({"id": 1, "sources": ["src"], "products": []}, ctx, on_lead=sender.add)
    await sender.flush(force=True)
    assert _time.monotonic() - t < 1.0  # before the fix: 4 x 0.3 s, one send per worker slot
    assert SlowSite.sent == 4 and ctx.store.outbox_size() == 0


# ---- Real headless browser against a local test server (skipped if Playwright is not installed) ----

def _local_server(routes: dict[str, tuple[str, bytes]]):
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ctype, body = routes.get(self.path, ("text/plain", None))
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def test_real_browser_blocks_websockets_and_oversized_files():
    pytest.importorskip("playwright")
    import socket
    from kjs_agent.browser import Renderer

    # Something "internal" the page will try to reach by WebSocket: must never get a connection.
    trap = socket.socket()
    trap.bind(("127.0.0.1", 0))
    trap.listen()
    trap.setblocking(False)
    trap_port = trap.getsockname()[1]

    page = f"""<html><head><title>start</title></head><body><p id="c">no contacts yet</p>
<script>try {{ new WebSocket("ws://127.0.0.1:{trap_port}/x"); }} catch (e) {{}}</script>
<script src="/big.js"></script>
<script>document.getElementById("c").textContent = "Email: buying@jsfoods.example";</script>
</body></html>""".encode()
    big = b"document.title='BIG RAN';" + b"/*" + b"x" * 2_000_000 + b"*/"
    srv = _local_server({"/": ("text/html", page), "/big.js": ("application/javascript", big)})
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    async def only_test_server(url):  # stands in for the public-address guard: allows only the test server
        if not url.startswith(base):
            raise BlockedURL("not allowed in test")

    r = Renderer(Fetcher(AgentConfig(per_domain_delay=0), guard=only_test_server), timeout_seconds=15, max_bytes=500_000)
    try:
        got = await r.render(base + "/")
        if got is None and r.disabled_reason:
            pytest.skip(r.disabled_reason)
        assert got is not None
        assert "buying@jsfoods.example" in got.text   # page scripts still run
        assert "BIG RAN" not in got.text              # the 2 MB script was refused (limit 500 kB)
        with pytest.raises(BlockingIOError):
            trap.accept()                             # no WebSocket connection was made
    finally:
        await r.close()
        await r.fetcher.close()
        srv.shutdown()
        trap.close()


# ---- P1-08 / P1-14: instant coffee (E2E_TEST_PLAN.md) ----

COFFEE_PAGES = [  # (country, page text): all are real buyers of instant coffee, written the way websites write it
    ("AE", "Gulf Soluble Coffee Trading LLC is an importer of instant coffee (agglomerated and freeze-dried) for the GCC."),
    ("GB", "Thames Beverage Imports: spray dried instant coffee wholesaler, own label and catering packs."),
    ("AU", "Sydney distributor of instant coffee and soluble coffee for supermarkets."),
    ("SA", "شركة الرياض لتوزيع القهوة: موزع قهوة سريعة الذوبان في المملكة"),
    ("DE", "Hamburg Kaffee Import GmbH – Großhandel für löslichen Kaffee und Instantkaffee."),
    ("MA", "Casablanca Distribution: distributeur de café soluble au Maroc."),
    ("TR", "İstanbul Hazır Kahve İthalat: hazır kahve ithalatçısı."),
    ("MX", "Distribuidora Café México: distribuidor de café soluble secado por aspersión."),
]


@pytest.mark.parametrize("product", ["Agglomerated Instant Coffee", "Spray-Dried Instant Coffee"])
@pytest.mark.parametrize("country,text", COFFEE_PAGES, ids=[c for c, _ in COFFEE_PAGES])
def test_p1_08_instant_coffee_pages_match(product, country, text):
    c = classify(text, {"products": [product], "buyer_types": ["importer", "distributor", "wholesaler"]})
    assert c.matches and c.units == ["unit1"], c.reasons


def test_p1_08_exact_product_phrase_matches_today():
    # What works today: the page uses the task's exact phrase.
    c = classify("We import agglomerated instant coffee.", {"products": ["Agglomerated Instant Coffee"]})
    assert c.matches


@respx.mock
async def test_p1_14_instant_coffee_manufacturer_is_dropped():
    respx.get("https://melbournecoffee.example/robots.txt").respond(404)
    respx.get("https://melbournecoffee.example/").respond(200, html=(
        "<title>Melbourne Coffee Roasters</title><p>We manufacture instant coffee in our own factory. "
        "Email sales@melbournecoffee.example</p>"))
    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    f = Finding(source="web_search", external_id="melbournecoffee.example", name="Melbourne Coffee Roasters",
                website="https://melbournecoffee.example/", country="AU")
    task = {"id": 4, "products": ["coffee"], "buyer_types": ["importer", "distributor", "retail_chain"], "countries": ["AU"]}
    assert await enrich(f, task, ctx) is None
    await ctx.fetcher.close()


def test_k1_coffee_labels_and_spellings():
    sdc = {"products": ["Spray-Dried Instant Coffee"]}
    # Named on the page -> labelled with the specific product; hyphen or space both work.
    for text in ("We stock spray dried instant coffee.", "We stock spray-dried coffee.", "Café atomisé en vrac"):
        c = classify(text, sdc)
        assert c.matches and "spray-dried instant coffee" in c.products and c.units == ["unit1"], text
    # Only the general words -> still a match, but labelled "instant coffee", not "spray-dried".
    c = classify("Distributor of instant coffee in Sydney", sdc)
    assert c.matches and "instant coffee" in c.products and "spray-dried instant coffee" not in c.products
    # Not instant coffee at all -> no match.
    assert not classify("Specialty coffee shop and roastery, espresso beans", sdc).matches
    assert not classify("We sell wafers and biscuits", {"products": ["Agglomerated Instant Coffee"]}).matches
    # A typed name that contains a known product uses its vocabulary ("Instant Coffee Powder" -> instant coffee).
    assert classify("Importateur de café soluble", {"products": ["Instant Coffee Powder"]}).matches
    assert not classify("Specialty coffee shop and roastery", {"products": ["Instant Coffee Powder"]}).matches


@respx.mock
async def test_k5_osm_survives_error_pages_and_skips_only_the_failing_city(monkeypatch):
    from kjs_agent.connectors import osm
    from kjs_agent.fetch import asyncio as fetch_asyncio

    async def no_sleep(_):
        return None
    monkeypatch.setattr(fetch_asyncio, "sleep", no_sleep)

    def place(lat):
        return [{"osm_type": "node", "boundingbox": [str(lat), str(lat + 1), "151", "152"], "address": {"country_code": "au"}}]
    respx.get(osm.NOMINATIM, params={"q": "Sydney, Australia"}).respond(json=place(-34))
    respx.get(osm.NOMINATIM, params={"q": "Melbourne, Australia"}).respond(json=place(-38))
    sydney = {"elements": [{"type": "node", "id": 1, "tags": {"name": "Sydney Grocery Wholesale", "shop": "wholesale"}}]}
    main, backup = osm.OVERPASS_SERVERS

    def main_server(request):  # busy for Sydney, fine for nothing else
        return httpx.Response(502)

    def backup_server(request):
        body = request.content.decode()
        if "-34" in body:
            return httpx.Response(200, json=sydney)  # Sydney works on the backup
        return httpx.Response(200, html="<html><body>Error: runtime error: open64 failed</body></html>")  # Melbourne: error page
    respx.post(main).mock(side_effect=main_server)
    respx.post(backup).mock(side_effect=backup_server)

    ctx = Ctx(Fetcher(AgentConfig(per_domain_delay=0), guard=_allow))
    task = {"id": 4, "locations": ["Melbourne, Australia", "Sydney, Australia"], "buyer_types": ["wholesaler"]}
    found = await osm.OSMConnector().find(task, ctx)
    assert [f.name for f in found] == ["Sydney Grocery Wholesale"]  # Melbourne skipped, Sydney kept

    # Every city failing is reported as a failed source, so the run report shows it.
    with pytest.raises(RuntimeError, match="every city"):
        await osm.OSMConnector().find({"id": 4, "locations": ["Melbourne, Australia"]}, ctx)
    await ctx.fetcher.close()
