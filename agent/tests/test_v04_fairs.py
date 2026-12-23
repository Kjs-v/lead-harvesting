"""Trade fair exhibitor lists: Anuga / ISM (Koelnmesse) and SIAL Paris (Comexposium). Page layouts copied from the
real sites (Dec 2026), cut down."""
import json
from urllib.parse import quote

from kjs_agent.config import AgentConfig
from kjs_agent.connectors import CONNECTORS
from kjs_agent.connectors.fairs import (FAIRS, FairConnector, country_code, koelnmesse_search_url,
                                        parse_comexposium_exhibitor, parse_koelnmesse_exhibitor, parse_koelnmesse_list,
                                        search_names)
from kjs_agent.fetch import Page
from kjs_agent.store import Store


def km_item(slug, name, country, stand="Hall 1.2 | H007a", sponsored_name_p=False):
    extra = f"<p>{name}</p>" if sponsored_name_p else ""
    return f'''<div class="item"><div class="inner"><div class="col_3 clfix">
      <div onclick="trackSearchResultClick(this)" class="col col1ergebnis">
        <a href="/exhibitor/{slug}/" title="{name}   " class="initial_noline db-aslink">
          <strong class="">{name}   </strong></a>
        {extra}<p>
          {country}  </p>
        <p>
        </p>
      </div><!-- //col-->
      <div class="col advertP col3ergebnis"><p><a href="/anuga-exhibitors/hall-plan/?route=x" class="x"><span>{stand}</a></p></div><!-- //col-->
    </div></div></div>'''


def km_list(items, starts=(0,)):
    pages = "".join(f'<a href="/anuga-exhibitors/list-of-exhibitors/?route=aussteller/blaettern&&start={s}&paginatevalues=x">p</a>'
                    for s in starts)
    return "<html><body>" + "".join(items) + pages + "</body></html>"


def km_exhibitor(name, email, phone, url, locality, channels=("Products for the food wholesale and retail trade",)):
    ld = {"@context": "https://schema.org", "@type": "Organization",
          "address": {"@type": "PostalAddress", "addressLocality": locality, "postalCode": "364290",
                      "streetAddress": "Road 160"},
          "email": f"mailto:{email}", "faxNumber": "", "name": name, "telephone": phone, "url": url}
    groups = "".join(f"<div class='asdb54-singleInfo-gruppierung'>{c}</div>" for c in channels)
    return f'''<html><body>
      <div class="db-acc db-closed"><div class="db-acctitle"><img alt="close"><b>Distribution channels</b>
      </div>
      <div class="asdb-cap-products-list" style="display:none;"><div class="x"><div class="additionalInfo"><div class="infocontainer">
      <div class="asdb54-infodescription">{groups}<div class='asdb54-singleInfo-gruppierung'></div></div></div></div></div>
      </div><!-- asdb-cap-products-list --></div>
      <img src="https://backends.koelnmesse.io/ausstellerlogos/2025/0250/1/en/images/logo.gif">
      <script type="application/ld+json">{json.dumps(ld)}</script></body></html>'''


SIAL_EX = '''<html><body><ul><li class="CatalogBreadcrumb-item"><strong>Gulf Bites Trading LLC</strong></li></ul>
<p class="CatalogUpdateNote">Updated on 10/28/2026</p>
<div>Present on exhibition SIAL</div><div>Stands :</div><div>7 J353</div>
<h1>Gulf Bites Trading LLC</h1>
<div>Address</div><div>Al Quoz</div><div>00000 DUBAI</div><div>UNITED ARAB EMIRATES</div>
<a class="CatalogWebsiteLink-url" href="https://www.gulfbites.ae/">www.gulfbites.ae</a>
<div>Thematic tours:</div><div>Private-label brands</div>
<div>Company details</div><div>Description :</div>
<!-- , pas <p> : le texte vient d'un WYSIWYG -->
<div>Importer and distributor of biscuits, wafers and instant coffee across the GCC.</div>
<div>Activity fields :</div><div>Grocery products</div><div>Biscuits and pastries</div><div>Certifications</div>
<a href="/en/exhibitors-2026/exhibitor/Gulf-Bites-Trading-LLC">self</a></body></html>'''


def sitemap(urls, index=False):
    tag = "sitemap" if index else "url"
    return ('<?xml version="1.0"?><urlset>' + "".join(f"<{tag}><loc>{u}</loc></{tag}>" for u in urls) + "</urlset>")


class FakeFetcher:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.calls: list[str] = []

    async def get(self, url, *, pdf=False, max_bytes=None):
        self.calls.append(url)
        if url not in self.pages:
            return None
        return Page(url=url, status=200, content_type="text/html; charset=utf-8", body=self.pages[url].encode())


class Ctx:
    def __init__(self, pages, budget=60):
        self.cfg = AgentConfig(per_domain_delay=0, fair_pages_per_run=budget)
        self.fetcher = FakeFetcher(pages)
        self.store = Store(":memory:")

    def log(self, m):
        pass


ANUGA = FAIRS["anuga"]


def anuga_pages():
    return {
        koelnmesse_search_url(ANUGA, "wafers"): km_list([
            km_item("bello", "Bello Foods Ltd", "Nigeria"),
            km_item("bello", "Bello Foods Ltd", "Nigeria"),  # sponsored: listed twice
            km_item("_trung", "Trung Nguyen Group", "Viet Nam", sponsored_name_p=True),
        ], starts=(0, 20)),
        koelnmesse_search_url(ANUGA, "wafers", 20): km_list([km_item("kano", "Kano Sweets Ltd", "Nigeria")], starts=(0, 20)),
        koelnmesse_search_url(ANUGA, "importer"): km_list([
            km_item("lagos_imp", "Lagos Importers Ltd", "Nigeria"),
            km_item("meat_imp", "Abuja Meat Importers", "Nigeria"),
        ]),
        "https://www.anuga.com/exhibitor/bello/": km_exhibitor("Bello Foods Ltd", "sales@bellofoods.ng", "+234 803 123 4567",
                                                              "https://www.bellofoods.ng", "Lagos , Nigeria"),
        "https://www.anuga.com/exhibitor/kano/": km_exhibitor("Kano Sweets Ltd", "info@kanosweets.ng", "", "", "Kano , Nigeria"),
        "https://www.anuga.com/exhibitor/lagos_imp/": km_exhibitor(
            "Lagos Importers Ltd", "buy@lagosimp.ng", "", "https://lagosimp.ng", "Lagos , Nigeria",
            channels=("Imports of wafers and biscuits for retail",)),
        "https://www.anuga.com/exhibitor/meat_imp/": km_exhibitor(
            "Abuja Meat Importers", "x@meat.ng", "", "https://meat.ng", "Abuja , Nigeria", channels=("Frozen beef",)),
    }


def test_search_names_and_countries():
    assert search_names(["Spray-Dried Instant Coffee", "wafers"]) == [
        "spray dried instant coffee", "instant coffee", "soluble coffee", "wafers", "wafer"]
    assert [country_code(x) for x in ("India", "Türkiye", "United States of America", "UNITED ARAB EMIRATES",
                                      "Viet Nam", "Nowhere land", "")] == ["IN", "TR", "US", "AE", "VN", None, None]


def test_koelnmesse_list_and_exhibitor_page():
    items, starts = parse_koelnmesse_list(km_list([km_item("a", "A Co", "India"), km_item("a", "A Co", "India"),
                                                   km_item("t", "T Group", "Viet Nam", sponsored_name_p=True)], (0, 20, 40)))
    assert [(i["path"], i["name"], i["country"], i["stand"]) for i in items] == [
        ("/exhibitor/a/", "A Co", "India", "Hall 1.2 | H007a"), ("/exhibitor/t/", "T Group", "Viet Nam", "Hall 1.2 | H007a")]
    assert starts == [0, 20, 40]
    d = parse_koelnmesse_exhibitor(km_exhibitor("N Co", "sales@n.in", "+91 98795 06095", "https://www.n.in", "Mahuva , India"))
    assert d["emails"] == ["sales@n.in"] and d["phones"] == ["+91 98795 06095"] and d["website"] == "https://www.n.in"
    assert d["city"] == "Mahuva" and d["country"] == "IN" and d["year"] == "2025"
    assert d["facts"] == ["Distribution channels: Products for the food wholesale and retail trade"]
    broken = km_exhibitor("N Co", "sales@n.in", "1", "javascript:alert(1)", "X").replace('"@type": "Organization",', '"@type": "Organization",,')
    d = parse_koelnmesse_exhibitor(broken)  # not valid JSON: read field by field; a non-web address is ignored
    assert d["emails"] == ["sales@n.in"] and d["website"] is None


async def test_anuga_reads_product_and_buyer_searches_and_keeps_the_right_ones():
    ctx = Ctx(anuga_pages())
    task = {"id": 1, "products": ["wafers"], "countries": ["NG"], "fairs": ["anuga"]}
    conn = FairConnector()
    found = await conn.find(task, ctx)
    by = {f.name: f for f in found}
    assert set(by) == {"Bello Foods Ltd", "Kano Sweets Ltd", "Lagos Importers Ltd"}  # Vietnam left out; meat importer too
    b = by["Bello Foods Ltd"]
    assert b.source == "trade_fairs" and b.external_id == "anuga:exhibitor/bello" and b.country == "NG"
    assert b.website == "https://www.bellofoods.ng" and b.emails == ["sales@bellofoods.ng"] and b.phones == ["+234 803 123 4567"]
    assert b.url == "https://www.anuga.com/exhibitor/bello/" and b.city == "Lagos"
    assert b.snippet.startswith("Exhibitor at Anuga 2025 (Cologne) · Hall 1.2 | H007a · Distribution channels:")
    assert by["Lagos Importers Ltd"].buyer_hint == "importer"
    assert by["Kano Sweets Ltd"].website is None  # no website: the pipeline looks it up / keeps the fair's email
    assert "https://www.anuga.com/exhibitor/_trung/" not in ctx.fetcher.calls  # other country: page never opened
    assert any("Anuga: 5 exhibitors matched the searches, 3 kept, 1 from other countries left out" in n for n in conn.notes)

    # Next run: everything comes from the cache, nothing is fetched again.
    calls = len(ctx.fetcher.calls)
    again = await conn.find(task, ctx)
    assert {f.name for f in again} == set(by) and len(ctx.fetcher.calls) == calls


async def test_page_budget_stops_and_the_next_run_carries_on():
    ctx = Ctx(anuga_pages(), budget=3)
    task = {"id": 1, "products": ["wafers"], "countries": ["NG"], "fairs": ["anuga"]}
    conn = FairConnector()
    first = await conn.find(task, ctx)
    assert len(ctx.fetcher.calls) == 3 and any("budget" in n for n in conn.notes)
    seen = set(ctx.fetcher.calls)
    for _ in range(5):
        await conn.find(task, ctx)
    assert len(ctx.fetcher.calls) == len(set(ctx.fetcher.calls))  # no page fetched twice
    final = await conn.find(task, ctx)
    assert {f.name for f in final} == {"Bello Foods Ltd", "Kano Sweets Ltd", "Lagos Importers Ltd"}
    assert len(first) < len(final) and seen < set(ctx.fetcher.calls)


def test_comexposium_exhibitor_page():
    d = parse_comexposium_exhibitor(SIAL_EX)
    assert d["name"] == "Gulf Bites Trading LLC" and d["website"] == "https://www.gulfbites.ae/"
    assert d["country"] == "AE" and d["city"] == "DUBAI" and d["year"] == "2026"
    assert "Activity fields: Grocery products, Biscuits and pastries" in d["facts"]
    assert "Thematic tours: Private-label brands" in d["facts"]
    assert any("Importer and distributor of biscuits" in x for x in d["facts"])
    assert not any("WYSIWYG" in x for x in d["facts"])  # HTML comments are not text


SIAL = FAIRS["sial"]
CX = "https://cx.test/sitemaps/sial/en/eng-GB"
EX = "https://www.sialparis.com/en/exhibitors-2026/exhibitor"
PR = "https://www.sialparis.com/en/exhibitors-2026/product"


def sial_pages():
    return {
        SIAL.sitemap: sitemap([f"{CX}/exhibitor/sitemap-index.xml", f"{CX}/product/sitemap-index.xml",
                               f"{CX}/brand/sitemap-index.xml"], index=True),
        f"{CX}/exhibitor/sitemap-index.xml": sitemap([f"{CX}/exhibitor/sitemap.0.xml"], index=True),
        f"{CX}/product/sitemap-index.xml": sitemap([f"{CX}/product/sitemap.0.xml"], index=True),
        f"{CX}/exhibitor/sitemap.0.xml": sitemap([f"{EX}/Gulf-Bites-Trading-LLC", f"{EX}/Cheese-Makers-SA",
                                                  f"{EX}/Paris-Meat-Import-Export", f"{EX}/Trading-LLC"]),
        f"{CX}/product/sitemap.0.xml": sitemap([f"{PR}/Cream-Wafers-Gulf-Bites-Trading-LLC", f"{PR}/Brie-Cheese-Makers-SA",
                                                f"{PR}/Choco-Wafer-Rolls-Ankara-Gida",
                                                f"{PR}/Vanilla-Wafers-Gulf-Bites-Trading-LLC-2"]),
        f"{PR}/Cream-Wafers-Gulf-Bites-Trading-LLC": '<a href="/en/exhibitors-2026/exhibitor/Gulf-Bites-Trading-LLC">x</a>',
        f"{PR}/Choco-Wafer-Rolls-Ankara-Gida": '<a href="/en/exhibitors-2026/exhibitor/Ankara-Gida">x</a>',
        f"{EX}/Gulf-Bites-Trading-LLC": SIAL_EX,
        f"{EX}/Ankara-Gida": SIAL_EX.replace("Gulf Bites Trading LLC", "Ankara Gida").replace("UNITED ARAB EMIRATES", "TURKEY"),
        f"{EX}/Paris-Meat-Import-Export": SIAL_EX.replace("Gulf Bites Trading LLC", "Paris Meat Import Export")
        .replace("biscuits, wafers and instant coffee", "beef").replace("Biscuits and pastries", "Meat"),
    }


async def test_sial_uses_sitemaps_to_find_product_and_buyer_exhibitors():
    ctx = Ctx(sial_pages())
    conn = FairConnector()
    task = {"id": 2, "products": ["wafers"], "countries": ["AE"], "fairs": ["sial"]}
    found = await conn.find(task, ctx)
    assert [f.name for f in found] == ["Gulf Bites Trading LLC"]  # Turkish one: other country; meat importer: no wafers
    f = found[0]
    assert f.external_id == "sial:en/exhibitors-2026/exhibitor/Gulf-Bites-Trading-LLC" and f.country == "AE"
    assert f.website == "https://www.gulfbites.ae/" and f.buyer_hint == "importer"
    assert f.snippet.startswith("Exhibitor at SIAL Paris 2026 (Paris)")
    assert f"{PR}/Brie-Cheese-Makers-SA" not in ctx.fetcher.calls and f"{EX}/Cheese-Makers-SA" not in ctx.fetcher.calls
    # Gulf Bites' products are matched by their address (the longest exhibitor name wins over "Trading-LLC");
    # only the product whose exhibitor is not in the sitemap is opened.
    assert f"{PR}/Cream-Wafers-Gulf-Bites-Trading-LLC" not in ctx.fetcher.calls
    assert f"{PR}/Choco-Wafer-Rolls-Ankara-Gida" in ctx.fetcher.calls
    assert f"{CX}/brand/sitemap-index.xml" not in ctx.fetcher.calls
    assert any("SIAL Paris: 3 product pages and 3 importer/distributor names matched, 1 exhibitors kept" in n for n in conn.notes)


async def test_unreadable_fair_says_so_and_other_fairs_still_run():
    pages = anuga_pages()
    ctx = Ctx(pages)
    conn = FairConnector()
    found = await conn.find({"id": 3, "products": ["wafers"], "countries": ["NG"], "fairs": ["sial", "anuga", "nope"]}, ctx)
    assert {f.name for f in found} == {"Bello Foods Ltd", "Kano Sweets Ltd", "Lagos Importers Ltd"}
    assert any("SIAL Paris: the exhibitor catalogue could not be read" in n for n in conn.notes)
    assert await FairConnector().find({"id": 4, "products": ["wafers"], "fairs": []}, ctx) == []


def test_registered_as_a_source():
    assert isinstance(CONNECTORS["trade_fairs"], FairConnector)
    assert set(FAIRS) == {"anuga", "ism", "sial"}
    url = koelnmesse_search_url(FAIRS["ism"], "instant coffee", 20)
    assert url.startswith("https://www.ism-cologne.com/ism-cologne-exhibitors/list-of-exhibitors/?route=aussteller/blaettern&&start=20")
    assert quote('"stichwort":"instant coffee"', safe="") in url
