"""0.2.1: junk filter, more search engines, rotating searches, drop reasons, Wikidata fix, contacts for map shops."""
from collections import Counter

import httpx
import pytest
import respx

from kjs_agent.client import WebsiteClient
from kjs_agent.config import AgentConfig
from kjs_agent.connectors import osm, wikidata
from kjs_agent.connectors.base import Finding
from kjs_agent.connectors.searxng import SearxngConnector, build_queries, next_window, query_pool
from kjs_agent.fetch import Fetcher
from kjs_agent.main import sent_summary
from kjs_agent.pipeline import find_site
from kjs_agent.pipeline.find_site import SiteFinder, host_matches_name, lookup_possible, name_tokens
from kjs_agent.pipeline.run import enrich, run_task
from kjs_agent.safety.denylist import is_junk_host, is_junk_result
from kjs_agent.store import Store

SEARX = "http://searxng.test"


async def _allow(url):
    return None


class FakeVerifier:
    async def domain_accepts_mail(self, d):
        return False

    async def email_badge(self, e, company_domain, seen):
        return "likely"

    @staticmethod
    def phone_info(p):
        from kjs_agent.pipeline.verify import Verifier
        return Verifier.phone_info(p)

    @staticmethod
    def phone_badge(wa, own, n):
        return "unconfirmed"


class FakeAI:
    available = False


class Ctx:
    def __init__(self, searxng: bool = True, **cfg):
        self.cfg = AgentConfig(per_domain_delay=0, search_delay=0, searxng_url=SEARX if searxng else "", **cfg)
        self.fetcher = Fetcher(self.cfg, guard=_allow)
        self.verifier = FakeVerifier()
        self.ai = FakeAI()
        self.store = Store(":memory:")

    def log(self, m):
        pass


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    from kjs_agent.fetch import asyncio as fetch_asyncio

    async def nothing(_):
        return None
    monkeypatch.setattr(fetch_asyncio, "sleep", nothing)
    monkeypatch.setattr(wikidata.asyncio, "sleep", nothing)


# ---------- Fix 1: junk filter ----------
@pytest.mark.parametrize("host", [
    "www.google.co.in", "edu.google.co.in", "google.com.au", "www.bing.com", "au.yahoo.com", "amazon.com.au",
    "nationallawuniversitydelhi.in", "www.unilag.edu.ng", "www.ox.ac.uk", "www.health.gov.au", "www.usda.gov",
    "stanford.edu", "www.seek.com.au", "www.abc.net.au", "en.wikipedia.org", "www.trustpilot.com",
    "www.uq.edu.au", "www.agric.gov.ng",
])
def test_junk_hosts(host):
    assert is_junk_host(host)


@pytest.mark.parametrize("host", [
    "bellofoods.ng", "www.universalfoods.com", "coffeeimporters.com.au", "www.woolworths.com.au", "go-coffee.de",
    "sanjudasdeli.com", "www.newsagency-supplies.com.au",
    # review fix: common words in real company names are not schools
    "coffeeacademy.com.au", "collegestreetfoods.com", "schoolhousebakery.com", "oldschoolgrocer.com",
    "shop.go.com", "www.int.com", "coffee-institute.example",
])
def test_real_company_hosts_kept(host):
    assert not is_junk_host(host)


def test_junk_titles():
    assert is_junk_result("Instant coffee - Wikipedia")
    assert is_junk_result("What is instant coffee and how is it made?")
    assert is_junk_result("Instant Coffee Jobs in Sydney NSW - SEEK")
    assert is_junk_result("Top 10 instant coffee brands in Australia")
    assert not is_junk_result("Bello Foods | Importers of Instant Coffee")
    assert not is_junk_result("News | Sydney Coffee Importers Pty Ltd")


# ---------- Fix 3: rotating searches ----------
AU_TASK = {"id": 2, "name": "Instant Coffee Powder - Australia", "products": ["Instant Coffee Powder"], "countries": ["AU"],
           "languages": ["en"], "buyer_types": ["importer", "distributor", "retail_chain", "retailer", "brand"],
           "sources": ["web_search"], "max_companies_per_run": 100}


def test_query_pool_is_large_and_starts_with_the_old_searches():
    pool = query_pool(AU_TASK)
    first = [q for q, _ in pool[:5]]
    assert first == build_queries(AU_TASK, 5)  # the same first searches as before
    queries = {q for q, _ in pool}
    assert len(pool) >= 60  # was 5
    assert "soluble coffee importer Australia" in queries and "3 in 1 coffee mix distributor Australia" in queries
    assert "Instant Coffee Powder supermarket chain Australia" in queries
    assert ("Instant Coffee Powder importer Australia", 2) in pool  # later result pages too


def test_query_pool_uses_cities():
    pool = query_pool({**AU_TASK, "locations": ["Sydney, Australia", "Melbourne"]})
    assert ("Instant Coffee Powder distributor Sydney", 1) in pool and ("food importer Melbourne", 1) in pool


def test_next_window_wraps_round():
    assert next_window(30, 0, 12) == list(range(12))
    assert next_window(30, 24, 12) == [24, 25, 26, 27, 28, 29, 0, 1, 2, 3, 4, 5]
    assert next_window(5, 3, 12) == [0, 1, 2, 3, 4]
    assert next_window(0, 0, 12) == []


def _searx_results(request):
    q = request.url.params["q"]
    page = request.url.params.get("pageno", "1")
    slug = "".join(ch for ch in q.lower() if ch.isalnum())[:30]
    return httpx.Response(200, json={
        "results": [
            {"url": f"https://{slug}-p{page}.example/", "title": f"{q} company", "content": "importer"},
            {"url": "https://edu.google.co.in/intl/ALL_in/", "title": "Google for Education"},
            {"url": "https://nationallawuniversitydelhi.in/", "title": "National Law University"},
        ],
        "unresponsive_engines": [["brave", "too many requests"], ["duckduckgo", "CAPTCHA"]],
    })


@respx.mock
async def test_each_run_asks_new_searches_and_leaves_out_junk():
    respx.get(f"{SEARX}/search").mock(side_effect=_searx_results)
    ctx = Ctx(max_queries_per_run=12)
    conn = SearxngConnector()
    run1 = await conn.find(AU_TASK, ctx)
    notes1 = conn.notes
    run2 = await conn.find(AU_TASK, ctx)
    sites1, sites2 = {f.website for f in run1}, {f.website for f in run2}
    assert len(sites1) == 12 and len(sites2) == 12 and not sites1 & sites2  # run 2 reaches different companies
    assert not any("google" in s or "university" in s for s in sites1 | sites2)
    assert notes1[0].startswith("Searches 1–12 of ") and conn.notes[0].startswith("Searches 13–24 of ")
    assert any("24 junk results left out" in n for n in notes1)
    assert any("brave (too many requests)" in n and "duckduckgo (CAPTCHA)" in n for n in notes1)
    await ctx.fetcher.close()


@respx.mock
async def test_no_engine_answering_is_reported_as_failed():
    respx.get(f"{SEARX}/search").respond(json={"results": [], "unresponsive_engines": [["brave", "too many requests"]]})
    ctx = Ctx(max_queries_per_run=3)
    with pytest.raises(RuntimeError, match="No search engine gave results"):
        await SearxngConnector().find(AU_TASK, ctx)
    await ctx.fetcher.close()


# ---------- Fix 4: drop reasons ----------
COFFEE_HOME = "<title>Sydney Coffee Importers</title><p>We import instant coffee for Australian retailers.</p>"


@respx.mock
async def test_run_report_says_why_companies_were_dropped(monkeypatch):
    from kjs_agent.pipeline import run as run_mod

    class Src:
        name = "web_search"
        notes = ["a note from the source"]

        async def find(self, task, ctx):
            return [
                Finding(source="web_search", external_id="good", name="Sydney Coffee Importers", website="https://good.example/"),
                Finding(source="web_search", external_id="cars", name="Cars", website="https://cars.example/"),
                Finding(source="web_search", external_id="down", name="Down", website="https://down.example/"),
                Finding(source="web_search", external_id="maker", name="Maker", website="https://maker.example/"),
                Finding(source="web_search", external_id="good2", name="Again", website="https://good.example/"),
                Finding(source="web_search", external_id="blocked", name="Nestle", website="https://nestle.example/"),
            ]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"web_search": Src()})
    for host, html in {"good": COFFEE_HOME, "cars": "<p>We sell cars</p>",
                       "maker": "<p>Instant coffee manufacturer with our own factory and production plant.</p>"}.items():
        respx.get(f"https://{host}.example/robots.txt").respond(404)
        respx.get(f"https://{host}.example/").respond(200, html=html)
    respx.get("https://down.example/robots.txt").respond(404)
    respx.get("https://down.example/").respond(503)
    ctx = Ctx()
    task = {"id": 7, "products": ["instant coffee"], "buyer_types": ["importer"], "sources": ["web_search"]}
    res = await run_task(task, ctx, blocked_domains={"nestle.example"})
    rep = res.reports[0]
    assert [l["name"] for l in res.leads] == ["Sydney Coffee Importers"]
    assert rep.details["notes"] == ["a note from the source"]
    assert rep.details["dropped"] == {"product_not_found": 1, "site_unreadable": 1, "competitor": 1, "duplicate": 1,
                                      "blocked": 1}
    # Second run: everything already checked is counted as such
    res2 = await run_task(task, ctx, blocked_domains={"nestle.example"})
    assert res2.reports[0].details["dropped"]["already_checked"] == 4
    await ctx.fetcher.close()


async def test_companies_over_the_run_limit_wait_for_the_next_run(monkeypatch):
    from kjs_agent.pipeline import run as run_mod

    class Src:
        name = "directory_pages"

        async def find(self, task, ctx):
            return [Finding(source="directory_pages", external_id=str(i), name=f"Shop {i}", phones=["+61 2 9374 4000"])
                    for i in range(5)]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"directory_pages": Src()})
    ctx = Ctx()
    task = {"id": 8, "products": [], "sources": ["directory_pages"], "max_companies_per_run": 3}
    res = await run_task(task, ctx)
    assert len(res.leads) == 3 and res.reports[0].details["dropped"] == {"next_run": 2}
    res = await run_task(task, ctx)  # the 2 left over are done now
    assert len(res.leads) == 2 and res.reports[0].details["dropped"] == {"already_checked": 3}


def test_sent_summary_counts_review_as_new():
    leads = [{"source": "osm", "external_key": k} for k in "abcde"] + [{"source": "web_search", "external_key": "z"}]
    outcome = {"a": "added", "b": "review", "c": "merged", "d": "error: ValueError"}
    assert sent_summary(leads, "osm", outcome) == (2, {"added": 1, "review": 1, "merged": 1, "error": 1, "waiting": 1})


@respx.mock
async def test_client_marks_leads_that_went_to_review():
    respx.post("http://site.test/internal/agent/leads").respond(
        json={"results": {"a": "added", "b": "added", "c": "merged"}, "review": ["b"]})
    site = WebsiteClient("http://site.test", "s" * 40)
    assert await site.send_leads([{"external_key": k} for k in "abc"]) == {"a": "added", "b": "review", "c": "merged"}
    # An older website without the review list still works
    respx.post("http://site.test/internal/agent/leads").respond(json={"results": {"a": "added"}})
    assert await site.send_leads([{"external_key": "a"}]) == {"a": "added"}


# ---------- Fix 6: Wikidata ----------
def test_wikidata_query_is_the_light_one():
    q = wikidata.build_query("US")
    assert 'hint:Query hint:optimizer "None"' in q and "VALUES ?industry" in q and "wd:Q540912" in q
    assert "REGEX" not in q and '"US"' in q


@respx.mock
async def test_wikidata_busy_country_skipped_with_short_message():
    def answer(request):
        if '"US"' in request.url.params["query"]:
            return httpx.Response(500, text="java.util.concurrent.TimeoutException")
        return httpx.Response(200, json={"results": {"bindings": [
            {"c": {"value": "http://www.wikidata.org/entity/Q1"}, "cLabel": {"value": "Bello Foods"},
             "website": {"value": "https://bellofoods.ng"}, "industryLabel": {"value": "food industry"}}]}})
    route = respx.get(wikidata.ENDPOINT).mock(side_effect=answer)
    ctx = Ctx()
    conn = wikidata.WikidataConnector()
    found = await conn.find({"countries": ["US", "NG"]}, ctx)
    assert [f.name for f in found] == ["Bello Foods"]
    assert conn.notes == ["Wikidata was too busy for US; tried again next run"]
    assert route.call_count == 3  # US asked twice, NG once
    with pytest.raises(RuntimeError) as e:
        await conn.find({"countries": ["US"]}, ctx)
    assert str(e.value) == "Wikidata was too busy to answer for US. It will be tried again next run"
    await ctx.fetcher.close()


# ---------- Fix 7: map shops ----------
def test_map_search_only_asks_for_chains_unless_retailers_wanted():
    assert ("shop", "supermarket", '["brand"]') in osm.tags_for(["importer", "retail_chain"])
    assert ("shop", "supermarket") in osm.tags_for(["retailer"]) and ("shop", "supermarket") in osm.tags_for([])
    assert not any(t[1] == "supermarket" for t in osm.tags_for(["importer", "distributor"]))
    q = osm.build_query({"osm_type": "relation", "osm_id": 1}, osm.tags_for(["retail_chain"]))
    assert 'nwr["shop"="supermarket"]["brand"]["name"](area.a);' in q


def test_map_shop_labels_brand_and_social_links():
    fs = osm.parse_elements([
        {"type": "node", "id": 1, "tags": {"name": "Woolworths Bondi", "shop": "supermarket", "brand": "Woolworths",
                                           "brand:wikidata": "Q3249145", "contact:facebook": "woolworths"}},
        {"type": "node", "id": 2, "tags": {"name": "Arleny Mini Market", "shop": "supermarket",
                                           "instagram": "https://instagram.com/arleny"}},
        {"type": "node", "id": 3, "tags": {"name": "Kano Imports", "office": "import_export", "brand:website": "kanoimports.example"}},
    ], "au", "Sydney")
    chain, shop, office = fs
    assert chain.buyer_hint == "retail_chain" and chain.brand == "Woolworths" and chain.brand_wikidata == "Q3249145"
    assert chain.social == {"facebook": "https://www.facebook.com/woolworths"}
    assert shop.buyer_hint == "retailer" and shop.social == {"instagram": "https://instagram.com/arleny"}
    assert office.buyer_hint == "importer" and office.website == "http://kanoimports.example"


async def test_map_search_without_cities_says_so():
    conn = osm.OSMConnector()
    assert await conn.find({"id": 1, "locations": []}, Ctx()) == []
    assert conn.notes and "no cities" in conn.notes[0]


def test_shop_name_matching():
    assert name_tokens("San Judas Tadeo Deli & Grocery") == ["san", "judas", "tadeo"]
    assert lookup_possible("San Judas Tadeo Deli & Grocery") and lookup_possible("Arleny Mini Market")
    assert not lookup_possible("K&G Supermarket") and not lookup_possible("JR Grocery Store")
    assert not lookup_possible("Family Fresh Market")
    assert host_matches_name("www.sanjudastadeodeli.com", "San Judas Tadeo Deli & Grocery")
    assert host_matches_name("arlenyminimarket.com", "Arleny Mini Market")
    assert not host_matches_name("www.sanjudas-church.org", "San Judas Tadeo Deli & Grocery")
    assert not host_matches_name("bigmarket.com", "Arleny Mini Market")


def _shop(i, name, **kw):
    return Finding(source="osm", external_id=f"node/{i}", name=name, city="Newark", country="US", buyer_hint="retailer", **kw)


@respx.mock
async def test_shop_without_contacts_gets_its_own_website_and_contacts(monkeypatch):
    from kjs_agent.pipeline import run as run_mod

    def search(request):
        q = request.url.params["q"]
        if "Arleny" in q:
            return httpx.Response(200, json={"results": [
                {"url": "https://www.yelp.com/biz/arleny-mini-market-newark", "title": "Arleny Mini Market - Yelp"},
                {"url": "https://arlenymarket.example/", "title": "Arleny Mini Market | Newark NJ", "content": "Newark"}]})
        return httpx.Response(200, json={"results": [  # wrong company: must not be used
            {"url": "https://www.bigdelis.example/", "title": "Big Delis of New Jersey"}]})
    respx.get(f"{SEARX}/search").mock(side_effect=search)
    respx.get("https://arlenymarket.example/robots.txt").respond(404)
    respx.get("https://arlenymarket.example/").respond(
        200, html='<title>Arleny Mini Market</title><p>Call us: +1 973-555-0142. orders@arlenymarket.example</p>')

    class Map:
        name = "osm"
        notes: list = []

        async def find(self, task, ctx):
            return [_shop(1, "Arleny Mini Market"), _shop(2, "San Judas Tadeo Deli & Grocery"), _shop(3, "K&G Supermarket")]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"osm": Map()})
    ctx = Ctx()
    res = await run_task({"id": 3, "products": [], "sources": ["osm"], "countries": ["US"]}, ctx)
    leads = {l["name"]: l for l in res.leads}
    arleny = leads["Arleny Mini Market"]
    assert arleny["website"] == "https://arlenymarket.example/"
    assert {c.get("email") for c in arleny["contacts"]} >= {"orders@arlenymarket.example"}
    assert leads["San Judas Tadeo Deli & Grocery"]["website"] is None  # no matching site: no wrong contacts
    assert leads["K&G Supermarket"]["contacts"] == []                   # too short a name to search safely
    assert "websites found for 1 of 2 shops" in res.reports[0].details["notes"][-1]
    await ctx.fetcher.close()


@respx.mock
async def test_chain_stores_get_the_chains_website_once(monkeypatch):
    from kjs_agent.pipeline import run as run_mod
    wd = respx.get(find_site.WIKIDATA_API).respond(json={"claims": {"P856": [
        {"mainsnak": {"datavalue": {"value": "https://www.woolworths.com.au/shop"}}}]}})
    respx.get("https://www.woolworths.com.au/robots.txt").respond(404)
    respx.get("https://www.woolworths.com.au/").respond(200, html="<title>Woolworths</title><p>Supermarkets. Call 1300 767 969</p>")

    class Map:
        name = "osm"
        notes: list = []

        async def find(self, task, ctx):
            return [Finding(source="osm", external_id=f"node/{i}", name=f"Woolworths {s}", country="AU", brand="Woolworths",
                            brand_wikidata="Q3249145", buyer_hint="retail_chain") for i, s in enumerate(["Bondi", "Manly", "Parramatta"])]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"osm": Map()})
    ctx = Ctx()
    task = {"id": 4, "products": [], "sources": ["osm"], "countries": ["AU"]}
    res = await run_task(task, ctx)
    assert len(res.leads) == 1 and res.leads[0]["website"] == "https://woolworths.com.au/"
    assert res.leads[0]["name"] == "Woolworths" and "store found: Woolworths Bondi" in res.leads[0]["snippet"]
    assert res.reports[0].details["dropped"] == {"same_company": 2}
    assert wd.call_count == 1  # remembered for the other stores
    assert (await run_task(task, ctx)).leads == []  # all three stores are done for 30 days
    await ctx.fetcher.close()


@respx.mock
async def test_lookups_over_the_budget_wait_for_the_next_run(monkeypatch):
    from kjs_agent.pipeline import run as run_mod
    respx.get(f"{SEARX}/search").respond(json={"results": []})

    class Map:
        name = "osm"
        notes: list = []

        async def find(self, task, ctx):
            return [_shop(i, f"Shopname{i} Market") for i in range(5)]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"osm": Map()})
    ctx = Ctx(max_site_lookups=2)
    task = {"id": 5, "products": [], "sources": ["osm"]}
    res = await run_task(task, ctx)
    assert len(res.leads) == 2 and res.reports[0].details["dropped"] == {"next_run": 3}
    res = await run_task(task, ctx)
    assert len(res.leads) == 2 and res.reports[0].details["dropped"] == {"already_checked": 2, "next_run": 1}


async def test_no_lookup_without_web_search():
    finder = SiteFinder(Ctx(searxng=False), 10)
    assert await finder.find(_shop(1, "Arleny Mini Market")) is None


@respx.mock
async def test_enrich_keeps_map_social_links():
    ctx = Ctx()
    f = _shop(9, "Arleny Mini Market", phones=["+1 973-555-0142"], social={"instagram": "https://instagram.com/arleny"})
    lead = await enrich(f, {"id": 1, "products": []}, ctx, Counter())
    assert lead["social_links"] == {"instagram": "https://instagram.com/arleny"}
    await ctx.fetcher.close()


@respx.mock
async def test_map_server_ban_is_reported_not_hidden_as_zero_shops():
    respx.get(osm.NOMINATIM).respond(json=[{"osm_type": "node", "boundingbox": ["-34", "-33", "151", "152"],
                                            "address": {"country_code": "au"}}])
    main, backup = osm.OVERPASS_SERVERS
    respx.post(main).respond(json={"error": "Your queries are permanently banned from overpass-api.de."})
    respx.post(backup).respond(200, html="<html><body>Error: runtime error: open64 failed</body></html>")
    ctx = Ctx()
    with pytest.raises(RuntimeError, match="every city") as e:
        await osm.OSMConnector().find({"id": 1, "locations": ["Sydney, Australia"]}, ctx)
    assert "overpass-api.de refused: Your queries are permanently banned" in str(e.value)
    assert "overpass.kumi.systems: JSONDecodeError" in str(e.value)
    await ctx.fetcher.close()



# ---------- code-review fixes ----------
@respx.mock
async def test_failed_lookup_is_not_remembered_and_is_tried_again(monkeypatch):
    from kjs_agent.pipeline import run as run_mod
    blocked = {"on": True}

    def search(request):
        if blocked["on"]:
            return httpx.Response(200, json={"results": [], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
        return httpx.Response(200, json={"results": [{"url": "https://arlenymarket.example/", "title": "Arleny Mini Market Newark"}]})
    respx.get(f"{SEARX}/search").mock(side_effect=search)
    respx.get("https://arlenymarket.example/robots.txt").respond(404)
    respx.get("https://arlenymarket.example/").respond(200, html="<p>orders@arlenymarket.example</p>")

    class Map:
        name = "osm"
        notes: list = []

        async def find(self, task, ctx):
            return [_shop(1, "Arleny Mini Market")]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"osm": Map()})
    ctx = Ctx()
    task = {"id": 6, "products": [], "sources": ["osm"]}
    res = await run_task(task, ctx)
    assert res.leads == [] and res.reports[0].details["dropped"] == {"next_run": 1}
    assert "no answer from the search engines" in res.reports[0].details["notes"][-1]
    blocked["on"] = False  # engines answer again: the shop gets its website
    res = await run_task(task, ctx)
    assert res.leads[0]["website"] == "https://arlenymarket.example/"
    await ctx.fetcher.close()


async def test_lookups_switched_off_still_processes_shops(monkeypatch):
    from kjs_agent.pipeline import run as run_mod

    class Map:
        name = "osm"
        notes: list = []

        async def find(self, task, ctx):
            return [_shop(i, f"Shopname{i} Market") for i in range(3)]
    monkeypatch.setattr(run_mod, "CONNECTORS", {"osm": Map()})
    ctx = Ctx(max_site_lookups=0)
    res = await run_task({"id": 9, "products": [], "sources": ["osm"]}, ctx)
    assert len(res.leads) == 3 and "dropped" not in res.reports[0].details


@respx.mock
async def test_searches_lost_to_blocked_engines_are_asked_again():
    state = {"blocked_after": 0}
    asked: list[str] = []

    def answer(request):
        asked.append(request.url.params["q"])
        if len(asked) > state["blocked_after"]:
            return httpx.Response(200, json={"results": [], "unresponsive_engines": [["brave", "too many requests"]]})
        return _searx_results(request)
    respx.get(f"{SEARX}/search").mock(side_effect=answer)
    ctx = Ctx(max_queries_per_run=4)
    conn = SearxngConnector()
    with pytest.raises(RuntimeError):
        await conn.find(AU_TASK, ctx)  # every search refused
    assert ctx.store.rotation_get(2) == 0  # nothing skipped
    state["blocked_after"] = 6            # 2 more answered (asked 5 and 6), then refused
    await conn.find(AU_TASK, ctx)
    assert ctx.store.rotation_get(2) == 2  # moved on only past the 2 answered
    await ctx.fetcher.close()


def test_single_shop_operator_is_not_a_chain_and_social_links_are_clean():
    shop, chain = osm.parse_elements([
        {"type": "node", "id": 1, "tags": {"name": "Golden Market", "shop": "supermarket", "operator": "Smith Family Pty Ltd",
                                           "contact:facebook": "facebook.com/goldenmarketlagos",
                                           "instagram": "www.instagram.com/golden", "twitter": "@golden"}},
        {"type": "node", "id": 2, "tags": {"name": "Spar Ikeja", "shop": "supermarket", "operator": "SPAR Nigeria",
                                           "operator:wikidata": "Q610492"}},
    ], "ng", "Lagos")
    assert shop.brand is None and shop.buyer_hint == "retailer"
    assert shop.social == {"facebook": "https://facebook.com/goldenmarketlagos", "instagram": "https://www.instagram.com/golden",
                           "twitter": "https://x.com/golden"}
    assert chain.brand == "SPAR Nigeria" and chain.brand_wikidata == "Q610492"


def test_run_report_details_kept_small():
    import json
    from kjs_agent.main import fit_details
    big = {"notes": ["Search engines that refused: " + "x" * 3000] * 20, "dropped": {"already_checked": 5}, "sent": {"added": 1}}
    small = fit_details(big)
    assert len(json.dumps(small)) <= 6000 and small["dropped"] == {"already_checked": 5} and small["sent"] == {"added": 1}
    assert all(len(n) <= 400 for n in small["notes"])
    ok = {"notes": ["fine"], "dropped": {"junk_site": 1}}
    assert fit_details(ok) == ok
