"""Trade fair exhibitor lists: Anuga and ISM (Koelnmesse, Cologne) and SIAL Paris (Comexposium).

The team ticks the fairs in a search task. The agent reads each fair's public exhibitor catalogue, politely (robots.txt,
5 s between pages of the same site, a page budget per run), and only for exhibitors that fit the task:
- Anuga / ISM: the catalogue's own keyword search, once per product name (instant coffee, soluble coffee, wafers...)
  and once per buyer word (importer, distributor...). The list shows each exhibitor's country, so other countries are
  left out before their page is opened. The exhibitor page gives the website, email, phone and address.
- SIAL: the catalogue's sitemaps (allowed by robots.txt; its search pages are not). Product pages whose name has a
  wanted product lead to their exhibitor; exhibitor names with a buyer word (import, distribution, trading) are read
  too. The exhibitor page gives the website, address and activity fields; contacts come from the company's website.

Pages already read are kept for FAIR_CACHE_DAYS, so each run reads new exhibitors instead of the same pages again.
Most exhibitors are manufacturers (possible competitors); the normal checks later keep importers, distributors and
other buyers, as for every source.
"""
import html as htmlmod
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import quote, urljoin, urlsplit

import pycountry

from ..pipeline.classify import _known_product, _norm, product_keys_for
from .base import Finding

FAIR_CACHE_DAYS = 30            # exhibitor pages and lists are read again after this
SITEMAP_CACHE_DAYS = 7
FAILED_RETRY_DAYS = 1         # a page that failed is asked again after this
SITEMAP_MAX_BYTES = 25_000_000  # SIAL's product sitemap is about 5 MB
LIST_PAGES_PER_SEARCH = 5       # Anuga / ISM: 20 exhibitors a page
SEARCH_WORDS_PER_PRODUCT = 3

# Words that mark a buyer among the exhibitors (importers, distributors, traders), in the catalogues' languages.
BUYER_SEARCH_WORDS = ["importer", "distributor", "wholesale"]
BUYER_NAME_RE = re.compile(r"\b(?:import\w*|distribu\w*|trading|traders?|wholesale\w*|negoce|négoce|grossiste|"
                           r"großhandel|grosshandel|handels\w*|ithalat\w*|comercial\w*)\b", re.I)
# English search names per product (the catalogues are in English); the typed product comes first.
EXTRA_NAMES = {
    "instant coffee": ["instant coffee", "soluble coffee", "3 in 1 coffee"],
    "agglomerated instant coffee": ["instant coffee", "soluble coffee"],
    "spray-dried instant coffee": ["instant coffee", "soluble coffee"],
    "coffee": ["coffee"],
    "wafers": ["wafer"],
    "biscuits": ["biscuits", "cookies"],
    "chocolate": ["chocolate"],
    "confectionery": ["confectionery"],
    "cakes": ["cakes"],
    "malt drinks": ["malt drink"],
    "beverages": ["powdered drinks", "beverages"],
    "stick packs": ["stick packs", "sachets"],
}


@dataclass(frozen=True)
class Fair:
    id: str
    name: str
    city: str
    kind: str          # "koelnmesse" | "comexposium"
    base: str
    list_path: str = ""          # koelnmesse: exhibitor search
    sitemap: str = ""            # comexposium: sitemap index of the catalogue


FAIRS: dict[str, Fair] = {
    "anuga": Fair("anuga", "Anuga", "Cologne", "koelnmesse", "https://www.anuga.com",
                  list_path="/anuga-exhibitors/list-of-exhibitors/"),
    "ism": Fair("ism", "ISM", "Cologne", "koelnmesse", "https://www.ism-cologne.com",
                list_path="/ism-cologne-exhibitors/list-of-exhibitors/"),
    "sial": Fair("sial", "SIAL Paris", "Paris", "comexposium", "https://www.sialparis.com",
                 sitemap="https://connect2.prod.comexposium-webservices.com/sitemaps/sial/en/eng-GB/sitemap.xml"),
}


# ---------------------------------------------------------------- helpers
def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(s or "")).strip()


def _visible_lines(fragment: str) -> list[str]:
    t = re.sub(r"<!--.*?-->|<script.*?</script>|<style.*?</style>", " ", fragment, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</(?:p|div|li|h\d|dt|dd|tr|span)>", "\n", t, flags=re.I)
    t = htmlmod.unescape(re.sub(r"<[^>]+>", " ", t))
    return [x for x in (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in t.split("\n")) if x]


ALIASES = {"usa": "US", "united states of america": "US", "uk": "GB", "great britain": "GB", "england": "GB",
           "türkiye": "TR", "turkiye": "TR", "turkey": "TR", "russia": "RU", "south korea": "KR", "korea": "KR",
           "korea, republic of": "KR", "vietnam": "VN", "viet nam": "VN", "iran": "IR", "taiwan": "TW",
           "czech republic": "CZ", "ivory coast": "CI", "côte d'ivoire": "CI", "uae": "AE", "the netherlands": "NL",
           "bolivia": "BO", "venezuela": "VE", "tanzania": "TZ", "moldova": "MD", "syria": "SY", "laos": "LA",
           "palestine": "PS", "hong kong": "HK", "macedonia": "MK", "north macedonia": "MK", "kosovo": "XK"}


@lru_cache(maxsize=2048)
def country_code(name: str | None) -> str | None:
    n = _clean(name or "").strip(" ,.")
    if not n:
        return None
    if n.lower() in ALIASES:
        return ALIASES[n.lower()]
    try:
        return pycountry.countries.lookup(n).alpha_2
    except LookupError:
        pass
    try:
        hits = pycountry.countries.search_fuzzy(n)
        return hits[0].alpha_2 if hits else None
    except LookupError:
        return None


def search_names(products: list[str]) -> list[str]:
    """Catalogue searches for the task's products: the typed name, then other English names buyers use."""
    out: list[str] = []
    for typed in products:
        pl = _norm(typed)
        known = _known_product(pl)
        names = [pl] + EXTRA_NAMES.get(known or "", [])
        for n in names[:SEARCH_WORDS_PER_PRODUCT + 1]:
            if n and n not in out:
                out.append(n)
    return out


@lru_cache(maxsize=64)
def _patterns(products: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    words = set(search_names(list(products)))
    for kws in product_keys_for(list(products)).values():
        words |= {w.lower() for w in kws if len(w) >= 4 and w.isascii()}
    return tuple(re.compile(r"\b" + r"[\s-]+".join(map(re.escape, w.split())) + r"s?\b", re.I) for w in sorted(words))


def _word_patterns(products: list[str]) -> tuple[re.Pattern, ...]:
    return _patterns(tuple(products))


def _last(url: str) -> str:
    return urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]


def exhibitor_of_product(product_url: str, by_slug: dict[str, str]) -> str | None:
    """The exhibitor page a product page belongs to, read from the end of its address (longest match wins).
    "-4" style endings (the 4th product of the same name) are ignored."""
    parts = re.sub(r"-\d+$", "", _last(product_url)).split("-")
    for i in range(1, len(parts)):
        if (hit := by_slug.get("-".join(parts[i:]))):
            return hit
    return None


def slug_words(url: str) -> str:
    return re.sub(r"[-_]+", " ", urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]).lower()


# ---------------------------------------------------------------- Koelnmesse (Anuga, ISM)
ITEM_RE = re.compile(r'<a href="(/exhibitor/[^"]+)" title="([^"]*)" class="initial_noline db-aslink">(.*?)</div><!-- //col-->',
                     re.S)


def parse_koelnmesse_list(page: str) -> tuple[list[dict], list[int]]:
    """Exhibitors on one page of the search result: [{path, name, country, stand}], and the other result pages."""
    items, seen = [], set()
    for m in ITEM_RE.finditer(page):
        path, name, rest = m.group(1), _clean(m.group(2)), m.group(3)
        if path in seen:
            continue  # sponsored entries are listed twice
        seen.add(path)
        ps = [_clean(re.sub(r"<[^>]+>", " ", p)) for p in re.findall(r"<p>(.*?)</p>", rest, re.S)]
        tail = page[m.end():m.end() + 2500]
        stand = re.search(r"<span>(Hall [^<]+)</a>", tail)
        ps = [p for p in ps if p and p.lower() != name.lower()]
        country = next((p for p in ps if country_code(p)), "")  # featured entries also print the name in a <p>
        items.append({"path": path, "name": name, "country": country,
                      "stand": _clean(stand.group(1)) if stand else ""})
    starts = sorted({int(x) for x in re.findall(r"[?&]start=(\d+)", page)})
    return items, starts


def koelnmesse_search_url(fair: Fair, word: str, start: int = 0) -> str:
    values = quote(json.dumps({"stichwort": word, "suchart": "alle"}, separators=(",", ":")))
    return f"{fair.base}{fair.list_path}?route=aussteller/blaettern&&start={start}&paginatevalues={values}"


def parse_koelnmesse_exhibitor(page: str) -> dict:
    """Website, email, phone and address from the page's schema.org block; distribution channels and markets."""
    out: dict = {"emails": [], "phones": [], "website": None, "city": None, "country": None, "address": None,
                 "facts": [], "year": None}
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        if '"Organization"' not in block:
            continue
        try:
            data = json.loads(block)
        except ValueError:
            data = {}
            for k in ("email", "telephone", "url", "name"):
                m = re.search(rf'"{k}"\s*:\s*"([^"]*)"', block)
                if m:
                    data[k] = m.group(1)
            m = re.search(r'"addressLocality"\s*:\s*"([^"]*)"', block)
            data["address"] = {"addressLocality": m.group(1)} if m else {}
        email = (data.get("email") or "").removeprefix("mailto:").strip()
        if "@" in email:
            out["emails"].append(email)
        if (tel := (data.get("telephone") or "").strip()):
            out["phones"].append(tel)
        url = (data.get("url") or "").strip()
        if url.lower().startswith(("http://", "https://")):
            out["website"] = url
        addr = data.get("address") or {}
        loc = _clean(addr.get("addressLocality") or "")
        if "," in loc:
            city, _, country = loc.rpartition(",")
            out["city"], out["country"] = _clean(city) or None, country_code(country)
        out["address"] = ", ".join(x for x in (_clean(addr.get("streetAddress") or ""), _clean(addr.get("postalCode") or ""), loc) if x) or None
        break
    for title, body in re.findall(r"<b>([^<]{3,80})</b>\s*</div>\s*<div class=\"asdb-cap-products-list\"[^>]*>(.*?)<!-- asdb-cap-products-list -->",
                                  page, re.S):
        vals = [_clean(v) for v in re.findall(r"singleInfo-gruppierung'>([^<]+)<", body) if _clean(v)]
        if vals:
            out["facts"].append(f"{_clean(title)}: {', '.join(vals[:25])}")
    if m := re.search(r"ausstellerlogos/(\d{4})/", page):
        out["year"] = m.group(1)
    return out


# ---------------------------------------------------------------- Comexposium (SIAL)
def sitemap_locs(xml: str) -> list[str]:
    return [htmlmod.unescape(u.strip()) for u in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml)]


def parse_comexposium_exhibitor(page: str) -> dict:
    out: dict = {"name": None, "website": None, "city": None, "country": None, "address": None, "facts": [],
                 "year": None, "emails": [], "phones": []}
    if m := re.search(r'CatalogBreadcrumb-item"><strong>([^<]+)</strong>', page):
        out["name"] = _clean(m.group(1))
    if m := (re.search(r'<a[^>]*class="[^"]*CatalogWebsiteLink-url[^"]*"[^>]*href="([^"]+)"', page)
             or re.search(r'<a[^>]*href="([^"]+)"[^>]*class="[^"]*CatalogWebsiteLink-url', page)):
        if m.group(1).lower().startswith(("http://", "https://")):
            out["website"] = htmlmod.unescape(m.group(1))
    if m := re.search(r"/exhibitors-(\d{4})/", page):
        out["year"] = m.group(1)
    start = page.find("CatalogUpdateNote")
    lines = _visible_lines(page[start:start + 80000] if start >= 0 else page)
    if "Address" in lines:
        i = lines.index("Address")
        addr = []
        for line in lines[i + 1:i + 8]:
            if line.lower().startswith(("www.", "http")) or line.endswith(":"):
                break
            addr.append(line)
        if addr:
            out["address"] = ", ".join(addr)[:500]
            out["country"] = country_code(addr[-1])
            if len(addr) >= 2:
                out["city"] = re.sub(r"^\d[\d\s-]*", "", addr[-2]).strip() or None

    def section(label: str, stop: tuple[str, ...]) -> list[str]:
        for i, line in enumerate(lines):
            if line.rstrip(" :").lower() == label.lower():
                vals = []
                for x in lines[i + 1:i + 40]:
                    if x.rstrip(" :").lower() in stop or x.endswith(":"):
                        break
                    vals.append(x)
                return vals
        return []

    stops = ("certifications", "partners", "products", "company details", "description", "activity fields",
             "thematic tours", "download pdf", "schedule a meeting", "press release")
    for label in ("Activity fields", "Thematic tours"):
        if vals := section(label, stops):
            out["facts"].append(f"{label}: {', '.join(dict.fromkeys(vals))}"[:600])
    if desc := section("Description", stops):
        out["facts"].append(" ".join(d for d in desc if not d.startswith((",", ":", ";")))[:800])
    return out


# ---------------------------------------------------------------- the source
class FairConnector:
    name = "trade_fairs"

    def __init__(self):
        self.notes: list[str] = []

    async def _cached(self, ctx, key: str, url: str, budget: list[int], parse, days=FAIR_CACHE_DAYS, max_bytes=None):
        """(data, fetched): from the cache, or fetched and parsed. data is None when the page can't be had now: out of
        this run's page budget (tried next run), or it failed (blocked, robots.txt, error: not asked again for a day)."""
        got = ctx.store.cache_get(key, days)
        if got is not None:
            return got, False
        if ctx.store.cache_get("failed:" + key, FAILED_RETRY_DAYS) is not None or budget[0] <= 0:
            return None, False
        budget[0] -= 1
        page = await (ctx.fetcher.get(url, max_bytes=max_bytes) if max_bytes else ctx.fetcher.get(url))
        if page is None:
            ctx.store.cache_set("failed:" + key, 1)
            return None, True
        data = parse(page.text)
        ctx.store.cache_set(key, data)
        return data, True

    def _finding(self, fair: Fair, ex_url: str, name: str, d: dict, stand: str = "", how: str = "") -> Finding:
        year = d.get("year")
        where = f"{fair.name}{' ' + year if year else ''} ({fair.city})"
        snippet = " · ".join(x for x in [f"Exhibitor at {where}", stand, *d.get("facts", [])] if x)
        text = " ".join(d.get("facts", []))
        hint = None
        if re.search(r"\bimport", text + " " + name, re.I):
            hint = "importer"
        elif re.search(r"\bdistribut|\bwholesale|\btrading\b", text + " " + name, re.I):
            hint = "distributor"
        return Finding(source=self.name, external_id=f"{fair.id}:{urlsplit(ex_url).path.strip('/')}"[:150],
                       name=name[:300], website=d.get("website"), country=d.get("country"), city=d.get("city"),
                       address=d.get("address"), emails=list(d.get("emails") or [])[:5],
                       phones=list(d.get("phones") or [])[:5], url=ex_url, snippet=snippet[:2000], buyer_hint=hint)

    async def _koelnmesse(self, fair: Fair, task: dict, ctx, budget: list[int], countries: set[str]) -> list[Finding]:
        words = search_names(task.get("products") or []) + BUYER_SEARCH_WORDS
        found: dict[str, tuple[dict, bool]] = {}  # exhibitor path -> (list item, found by a product search)
        for word in words:
            start = 0
            for _ in range(LIST_PAGES_PER_SEARCH):
                url = koelnmesse_search_url(fair, word, start)
                got, _ = await self._cached(ctx, f"{fair.id}:list:{word}:{start}", url, budget,
                                            lambda t: dict(zip(("items", "starts"), parse_koelnmesse_list(t))))
                if got is None:
                    break
                for it in got["items"]:
                    found.setdefault(it["path"], (it, word not in BUYER_SEARCH_WORDS))
                later = [s for s in got["starts"] if s > start]
                if not later:
                    break
                start = min(later)
        out: list[Finding] = []
        skipped_country = 0
        for path, (it, by_product) in found.items():
            code = country_code(it["country"])
            if countries and code not in countries:
                skipped_country += 1
                continue
            ex_url = urljoin(fair.base, path)
            d, _ = await self._cached(ctx, f"{fair.id}:ex:{path}", ex_url, budget, parse_koelnmesse_exhibitor)
            if d is None:
                continue
            d = {**d, "country": d.get("country") or code}
            if not by_product and not _mentions_product(it["name"] + " " + " ".join(d.get("facts", [])), task):
                continue  # an importer, but of other foods
            out.append(self._finding(fair, ex_url, it["name"], d, it.get("stand", "")))
        self.notes.append(f"{fair.name}: {len(found)} exhibitors matched the searches, {len(out)} kept"
                          + (f", {skipped_country} from other countries left out" if skipped_country else ""))
        return out

    async def _comexposium(self, fair: Fair, task: dict, ctx, budget: list[int], countries: set[str]) -> list[Finding]:
        index, _ = await self._cached(ctx, f"{fair.id}:sitemap", fair.sitemap, budget, sitemap_locs, SITEMAP_CACHE_DAYS)
        if not index:
            self.notes.append(f"{fair.name}: the exhibitor catalogue could not be read (blocked, robots.txt or error)")
            return []
        lists: dict[str, list[str]] = {"exhibitor": [], "product": []}
        for kind in lists:
            for sub_index in [u for u in index if f"/{kind}/" in u]:
                subs, _ = await self._cached(ctx, f"{fair.id}:sitemap:{sub_index}", sub_index, budget, sitemap_locs,
                                             SITEMAP_CACHE_DAYS)
                for sm in subs or []:
                    locs, _ = await self._cached(ctx, f"{fair.id}:sitemap:{sm}", sm, budget, sitemap_locs,
                                                 SITEMAP_CACHE_DAYS, max_bytes=SITEMAP_MAX_BYTES)
                    lists[kind] += locs or []
        patterns = _word_patterns(task.get("products") or [])
        product_pages = [u for u in lists["product"] if any(p.search(slug_words(u)) for p in patterns)]
        buyer_pages = [u for u in lists["exhibitor"] if BUYER_NAME_RE.search(slug_words(u))]
        exhibitors: dict[str, bool] = {}  # exhibitor page -> found by a product
        # A product's address ends with its exhibitor's ("...-Cream-Wafers-Gulf-Bites-Trading-LLC"): most products
        # are matched to their exhibitor without opening the product page. Only the rest are opened.
        by_slug = {_last(u): u for u in lists["exhibitor"]}
        unmatched = []
        for pu in product_pages:
            if eu := exhibitor_of_product(pu, by_slug):
                exhibitors.setdefault(eu, True)
            else:
                unmatched.append(pu)
        for pu in unmatched:
            got, _ = await self._cached(
                ctx, f"{fair.id}:product:{pu}", pu, budget,
                lambda t: sorted(set(re.findall(r'href="(/[^"]*/exhibitor/[^"#?]+)"', t)))[:3])
            for path in got or []:
                exhibitors.setdefault(urljoin(fair.base, path), True)
        for eu in buyer_pages:
            exhibitors.setdefault(eu, False)
        out: list[Finding] = []
        skipped_country = waiting = 0
        for eu, by_product in exhibitors.items():
            d, _ = await self._cached(ctx, f"{fair.id}:ex:{eu}", eu, budget, parse_comexposium_exhibitor)
            if d is None:
                waiting += 1
                continue
            if countries and d.get("country") not in countries:
                skipped_country += 1
                continue
            name = d.get("name") or slug_words(eu).title()
            if not by_product and not _mentions_product(name + " " + " ".join(d.get("facts", [])), task):
                continue
            out.append(self._finding(fair, eu, name, d))
        self.notes.append(f"{fair.name}: {len(product_pages)} product pages and {len(buyer_pages)} importer/distributor "
                          f"names matched, {len(out)} exhibitors kept"
                          + (f", {skipped_country} from other countries left out" if skipped_country else "")
                          + (f", {waiting} left for the next runs" if waiting else ""))
        return out

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        countries = {c.upper() for c in task.get("countries") or []}
        budget = [max(1, ctx.cfg.fair_pages_per_run)]
        out: list[Finding] = []
        fairs = [FAIRS[f] for f in task.get("fairs") or [] if f in FAIRS]
        if not fairs:
            self.notes.append("No trade fair ticked in this task")
            return []
        for fair in fairs:
            try:
                if fair.kind == "koelnmesse":
                    out += await self._koelnmesse(fair, task, ctx, budget, countries)
                else:
                    out += await self._comexposium(fair, task, ctx, budget, countries)
            except Exception as e:  # one fair's site changing must not stop the other fairs
                self.notes.append(f"{fair.name}: could not be read ({type(e).__name__})")
        if budget[0] <= 0:
            self.notes.append(f"Page budget for this run used up ({ctx.cfg.fair_pages_per_run} pages): "
                              "the next runs carry on where this one stopped")
        self.notes = [n[:300] for n in self.notes]
        return out


def _mentions_product(text: str, task: dict) -> bool:
    if not task.get("products"):
        return True
    return any(p.search(text) for p in _word_patterns(task["products"]))
