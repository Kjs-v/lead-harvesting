"""Finds the website of a shop from the map (OpenStreetMap) that came with no website, phone or email.

1. A chain store: the chain's own website from Wikidata (the map often names the chain's Wikidata id). That is the
   head office, which is where purchasing happens anyway.
2. Otherwise: one web search for "<name>" <city> <country>. A result is only accepted when its web address clearly
   carries the shop's own name, so another company's contacts are never attached to the lead.

Results are remembered for 30 days, so a chain with many stores is looked up once."""
import re
import unicodedata
from urllib.parse import urlsplit

from ..connectors.base import Finding, country_name
from ..connectors.searxng import search
from ..safety.denylist import is_junk_host

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
DEFERRED = "deferred"  # the search budget for this run is used up: try this shop next run
REMEMBER_DAYS = 30

# Words that say what kind of shop it is, not which one. They are ignored when matching a web address.
GENERIC = {
    "the", "and", "of", "de", "la", "el", "le", "les", "del", "y", "et", "und", "a", "an", "&",
    "supermarket", "supermarkets", "supermercado", "supermarche", "market", "markets", "mart", "minimarket", "mini",
    "grocery", "groceries", "grocer", "deli", "store", "stores", "shop", "shops", "food", "foods", "fresh", "family",
    "general", "wholesale", "wholesaler", "wholesalers", "cash", "carry", "trading", "traders", "trade", "import",
    "imports", "importer", "importers", "export", "exports", "distribution", "distributor", "distributors", "company",
    "co", "ltd", "limited", "llc", "inc", "plc", "pty", "gmbh", "sa", "sarl", "bv", "nv", "enterprise", "enterprises",
    "international", "intl", "group", "and", "sons", "brothers", "bros", "center", "centre", "corner", "express",
    "plus", "superstore", "hypermarket", "convenience", "bodega", "tienda", "abarrotes", "épicerie", "epicerie",
}


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return s


def name_tokens(name: str) -> list[str]:
    """The words that identify this shop: "San Judas Tadeo Deli & Grocery" -> ["san", "judas", "tadeo"]."""
    words = re.findall(r"[a-z0-9]+", _plain(name))
    return [w for w in words if w not in GENERIC]


def lookup_possible(name: str) -> bool:
    """Too little to go on ("K&G Supermarket", "JR Grocery") means a wrong match is likely: don't search."""
    return len("".join(name_tokens(name))) >= 5


def host_matches_name(host: str, name: str) -> bool:
    """True when the web address carries the shop's own name: every identifying word (from 3 letters) is in it,
    or all of them run together ("sanjudastadeo")."""
    tokens = name_tokens(name)
    if not tokens or not lookup_possible(name):
        return False
    h = re.sub(r"[^a-z0-9]", "", _plain(host).removeprefix("www."))
    joined = "".join(tokens)
    if joined in h:
        return True
    long = [t for t in tokens if len(t) >= 3]
    return bool(long) and all(t in h for t in long) and sum(map(len, long)) >= 5


def _root(url: str) -> str | None:
    parts = urlsplit(url if "://" in url else "http://" + url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.hostname}/"


class SiteFinder:
    """Looks up websites for one run, within a budget of web searches."""

    def __init__(self, ctx, budget: int):
        self.ctx, self.budget = ctx, budget
        self.searched = 0    # web searches made this run (the budget)
        self.looked = 0      # shops looked up by name (searched now, or remembered from an earlier run)
        self.found = 0       # ...of which a website was found
        self.from_chain = 0  # chain stores that got the chain's website
        self.failed = 0      # searches that got no answer (engines refused): tried again next run

    def needs_lookup(self, f: Finding) -> bool:
        return f.source == "osm" and not f.website and not f.emails and not f.phones

    async def find(self, f: Finding) -> str | None:
        """The shop's website root, None if none was found, or DEFERRED when this run's searches are used up."""
        store = self.ctx.store
        if f.brand_wikidata:
            key = f"wd:{f.brand_wikidata}"
            site = store.lookup_get(key, REMEMBER_DAYS)
            if site is None:
                site, answered = await self._wikidata_site(f.brand_wikidata)
                if answered:  # a failed request is not remembered: it is asked again next time
                    store.lookup_set(key, site or "")
            if site:
                self.from_chain += 1
                return site
        name = f.brand or f.name
        if not self.ctx.cfg.searxng_url or self.budget <= 0 or not lookup_possible(name):
            return None  # look-ups off (no web search, or a limit of 0): the shop is processed as it is
        key = f"name:{_plain(name)}|{_plain(f.city or '')}|{f.country or ''}" if not f.brand else f"brand:{_plain(f.brand)}|{f.country or ''}"
        site = store.lookup_get(key, REMEMBER_DAYS)
        if site is None:
            if self.searched >= self.budget:
                return DEFERRED
            self.searched += 1
            site, answered = await self._search_site(name, None if f.brand else f.city, f.country)
            if not answered:
                # Search failed or every engine refused: not remembered, so this shop is tried again next run.
                self.failed += 1
                return DEFERRED
            site = site or ""
            store.lookup_set(key, site)
        self.looked += 1
        if site:
            self.found += 1
        return site or None

    async def _wikidata_site(self, qid: str) -> tuple[str | None, bool]:
        """(website root or None, whether Wikidata answered)."""
        if not re.fullmatch(r"Q\d+", qid):
            return None, True
        try:
            r = await self.ctx.fetcher.api("GET", WIKIDATA_API, delay=1.0, retries=1,
                                           params={"action": "wbgetclaims", "entity": qid, "property": "P856", "format": "json"})
            for claim in r.json().get("claims", {}).get("P856", []):
                url = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
                if isinstance(url, str) and (root := _root(url)) and not is_junk_host(urlsplit(root).hostname):
                    return root, True
        except Exception:
            return None, False
        return None, True

    async def _search_site(self, name: str, city: str | None, country: str | None) -> tuple[str | None, bool]:
        """(website root or None, whether the search really answered)."""
        place = " ".join(x for x in (city, country_name(country) if country else "") if x)
        try:
            data = await search(self.ctx, f'"{name}" {place}'.strip())
        except Exception:
            return None, False
        results = data.get("results") or []
        if not results and data.get("unresponsive_engines"):
            return None, False  # no results because engines refused, not because there is no website
        for res in results[:10]:
            url = res.get("url") or ""
            host = urlsplit(url).hostname or ""
            if not url.startswith(("http://", "https://")) or is_junk_host(host):
                continue
            if not host_matches_name(host, name):
                continue
            # A one-word name ("Golden Market") could be another company's site: the result must also name the
            # shop's city or its full name.
            text = _plain(f"{res.get('title') or ''} {res.get('content') or ''}")
            if len(name_tokens(name)) == 1 and not ((city and _plain(city) in text) or _plain(name) in text):
                continue
            return _root(url), True
        return None, True

    def note(self) -> str | None:
        parts = []
        if self.from_chain:
            parts.append(f"{self.from_chain} chain stores got the chain's website")
        if self.looked:
            parts.append(f"websites found for {self.found} of {self.looked} shops that had no contact details")
        if self.failed:
            parts.append(f"{self.failed} look-ups got no answer from the search engines; tried again next run")
        if self.searched >= self.budget > 0:
            parts.append(f"search limit of {self.budget} a run reached")
        return "; ".join(parts) or None
