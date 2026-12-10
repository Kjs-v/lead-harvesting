"""Web search through the agent's own SearXNG instance, with queries in several languages.

Each task has a long list of searches (products and their other names, buyer words, cities, later result pages).
Every run asks the next few from that list and remembers where it stopped, so runs reach new companies instead of
asking the same questions again."""
from urllib.parse import urlsplit

from ..pipeline.classify import _known_product, _norm
from ..safety.denylist import is_junk_host, is_junk_result
from .base import Finding, country_name

TEMPLATES = {
    "en": ["{p} importer {c}", "{p} distributor {c}", "{p} wholesaler {c}"],
    "fr": ["importateur {p} {c}", "distributeur {p} {c}", "grossiste {p} {c}"],
    "es": ["importador {p} {c}", "distribuidor {p} {c}"],
    "pt": ["importador {p} {c}", "distribuidor {p} {c}"],
    "ar": ["مستورد {p} {c}", "موزع {p} {c}"],
    "tr": ["{p} ithalatçı {c}", "{p} distribütör {c}"],
    "de": ["{p} importeur {c}", "{p} großhandel {c}"],
}
BUYER_REQUEST_TEMPLATES = ["looking for {p} supplier {c}", "buy {p} RFQ {c}"]

# More English searches, used after the basic ones.
EXTRA_TEMPLATES = ["{p} supplier {c}", "{p} trading company {c}", "{p} cash and carry {c}", "{p} bulk buyer {c}",
                   "{p} importers list {c}", "{p} private label {c}"]
BUYER_TYPE_TEMPLATES = {
    "retail_chain": ["{p} supermarket chain {c}"],
    "retailer": ["{p} grocery store {c}"],
    "horeca": ["{p} foodservice distributor {c}"],
}
GENERAL_TEMPLATES = ["food importer {c}", "food and beverage distributor {c}", "FMCG distributor {c}"]
CITY_TEMPLATES = ["{p} distributor {city}", "{p} wholesaler {city}", "food importer {city}", "food distributor {city}"]

# Other English names buyers use for each known product. The typed product always comes first.
SEARCH_VARIANTS: dict[str, list[str]] = {
    "instant coffee": ["instant coffee", "soluble coffee", "instant coffee powder", "3 in 1 coffee mix", "coffee sachets",
                       "bulk instant coffee"],
    "agglomerated instant coffee": ["agglomerated instant coffee", "granulated instant coffee"],
    "spray-dried instant coffee": ["spray dried instant coffee", "spray dried coffee powder"],
    "coffee": ["coffee", "coffee products"],
    "wafers": ["wafers", "wafer biscuits", "cream wafers"],
    "biscuits": ["biscuits", "cookies", "crackers"],
    "chocolate": ["chocolate", "chocolate bars"],
    "confectionery": ["confectionery", "sweets", "candy"],
    "cakes": ["cakes", "packaged cakes", "snack cakes"],
    "malt drinks": ["malt drink", "malted drink powder"],
    "beverages": ["powdered drinks", "beverages"],
    "stick packs": ["stick packs", "sachets"],
}
# A specific coffee also searches for the general names, since most buyers just say "instant coffee".
VARIANT_FALLBACK = {"agglomerated instant coffee": "instant coffee", "spray-dried instant coffee": "instant coffee"}


def build_queries(task: dict, limit: int) -> list[str]:
    products = task.get("products") or ["food products"]
    countries = [country_name(c) for c in task.get("countries") or []] or [""]
    langs = task.get("languages") or ["en"]
    qs: list[str] = []
    # Interleave so a small limit still covers every product, country and language.
    for i in range(3):
        for c in countries:
            for p in products:
                for lang in langs:
                    t = TEMPLATES.get(lang, TEMPLATES["en"])
                    if i < len(t):
                        qs.append(t[i].format(p=p, c=c).strip())
                if i == 0:
                    qs += [t.format(p=p, c=c).strip() for t in BUYER_REQUEST_TEMPLATES]
    return _unique(qs)[:limit]


def product_variants(products: list[str]) -> list[str]:
    """The typed products first, then the other English names for them."""
    out = list(products)
    for p in products:
        key = _known_product(_norm(p))
        names = SEARCH_VARIANTS.get(key, []) + SEARCH_VARIANTS.get(VARIANT_FALLBACK.get(key, ""), [])
        out += names
    return _unique(out, key=_norm)


def query_pool(task: dict) -> list[tuple[str, int]]:
    """Every search for this task, as (query, result page), in the order they are asked."""
    base = build_queries(task, 10**6)
    products = task.get("products") or ["food products"]
    countries = [country_name(c) for c in task.get("countries") or []] or [""]
    langs = task.get("languages") or ["en"]
    variants = product_variants(products)
    extra: list[str] = []
    if "en" in langs:
        templates = TEMPLATES["en"] + BUYER_REQUEST_TEMPLATES[:1] + EXTRA_TEMPLATES
        for bt in task.get("buyer_types") or []:
            templates += BUYER_TYPE_TEMPLATES.get(bt, [])
        for t in templates:          # one template at a time across all names, so each run mixes products
            for c in countries:
                for p in variants:
                    extra.append(t.format(p=p, c=c).strip())
        extra += [t.format(c=c).strip() for t in GENERAL_TEMPLATES for c in countries if c]
    cities = [loc.split(",")[0].strip() for loc in task.get("locations") or [] if loc.strip()]
    city_qs = [t.format(p=variants[0], city=city) for city in cities for t in CITY_TEMPLATES]
    first = _unique(base + extra + city_qs)
    pages = [(q, 1) for q in first]
    pages += [(q, 2) for q in first[:20]] + [(q, 3) for q in first[:10]]  # later result pages reach smaller companies
    return pages


def _unique(items: list[str], key=lambda s: s) -> list[str]:
    seen, out = set(), []
    for x in items:
        k = key(x)
        if x and k not in seen:
            seen.add(k)
            out.append(x)
    return out


def next_window(pool_size: int, start: int, limit: int) -> list[int]:
    """Indexes of the searches for this run: `limit` of them from `start`, wrapping round at the end."""
    if pool_size <= 0:
        return []
    if pool_size <= limit:
        return list(range(pool_size))
    return [(start + i) % pool_size for i in range(limit)]


async def search(ctx, query: str, page: int = 1) -> dict:
    """One SearXNG search. Paced, so the free engines behind it are less likely to block the server."""
    params = {"q": query, "format": "json"}
    if page > 1:
        params["pageno"] = page
    r = await ctx.fetcher.api("GET", f"{ctx.cfg.searxng_url}/search", delay=ctx.cfg.search_delay, params=params)
    return r.json()


def blocked_engines(data: dict) -> dict[str, str]:
    return {str(e[0]): str(e[1]) for e in data.get("unresponsive_engines") or [] if isinstance(e, (list, tuple)) and len(e) >= 2}


class SearxngConnector:
    name = "web_search"

    def __init__(self):
        self.notes: list[str] = []

    @staticmethod
    def _collect(results: list[dict], task: dict, out: dict[str, Finding]) -> int:
        """Add the company sites among the results to `out`. Returns how many junk results were left out."""
        junk = 0
        for res in results[:15]:
            url = res.get("url") or ""
            host = (urlsplit(url).hostname or "").lower()
            if not url.startswith(("http://", "https://")):
                continue
            if is_junk_host(host) or is_junk_result(res.get("title")):
                junk += 1
                continue
            key = host.removeprefix("www.")
            if key in out:
                continue
            out[key] = Finding(source="web_search", external_id=key, name=(res.get("title") or key)[:300],
                               website=f"{urlsplit(url).scheme}://{host}/", url=url,
                               snippet=(res.get("content") or "")[:1000],
                               country=(task.get("countries") or [None])[0] if len(task.get("countries") or []) == 1 else None)
        return junk

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        if not ctx.cfg.searxng_url:
            raise RuntimeError("Web search is not configured (AGENT_SEARXNG_URL)")
        pool = query_pool(task)
        task_id = int(task.get("id") or 0)
        start = ctx.store.rotation_get(task_id) % len(pool) if pool else 0
        window = next_window(len(pool), start, ctx.cfg.max_queries_per_run)
        rotating = 0 < len(window) < len(pool)
        if len(window) == len(pool):
            self.notes.append(f"All {len(pool)} searches for this task")
        elif window:
            last = window[-1] + 1
            span = f"{start + 1}–{last}" if last > start else f"{start + 1}–{len(pool)} and 1–{last}"
            self.notes.append(f"Searches {span} of {len(pool)} for this task (the next run continues from there)")

        out: dict[str, Finding] = {}
        blocked: dict[str, str] = {}
        junk = 0
        answered = 0
        done = 0  # searches in the window up to the last one that got a real answer
        try:
            for n, i in enumerate(window, 1):
                q, page = pool[i]
                data = await search(ctx, q, page)
                refused = blocked_engines(data)
                blocked.update(refused)
                results = data.get("results", [])
                answered += bool(results)
                if results or not refused:
                    done = n
                junk += self._collect(results, task, out)
        finally:
            # Move on only past searches that were answered: ones lost to blocked engines or errors are asked again.
            if rotating:
                ctx.store.rotation_set(task_id, (start + done) % len(pool))
        if junk:
            self.notes.append(f"{junk} junk results left out (search sites, news, jobs, schools, government…)")
        if blocked:
            self.notes.append("Search engines that refused: " + ", ".join(f"{k} ({v})" for k, v in sorted(blocked.items())))
        if window and not answered and blocked:
            raise RuntimeError("No search engine gave results. " + self.notes[-1])
        return list(out.values())
