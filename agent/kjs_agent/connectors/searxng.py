"""Web search through the agent's own SearXNG instance, with queries in several languages."""
from urllib.parse import urlsplit

from ..safety.denylist import NOT_A_COMPANY, host_matches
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
    seen, out = set(), []
    for q in qs:
        if q not in seen:
            seen.add(q)
            out.append(q)
    return out[:limit]


class SearxngConnector:
    name = "web_search"

    async def find(self, task: dict, ctx) -> list[Finding]:
        if not ctx.cfg.searxng_url:
            raise RuntimeError("Web search is not configured (AGENT_SEARXNG_URL)")
        out: dict[str, Finding] = {}
        for q in build_queries(task, ctx.cfg.max_queries_per_run):
            r = await ctx.fetcher.api("GET", f"{ctx.cfg.searxng_url}/search", delay=3.0, params={"q": q, "format": "json"})
            for res in r.json().get("results", [])[:15]:
                url = res.get("url") or ""
                host = (urlsplit(url).hostname or "").lower()
                if not url.startswith(("http://", "https://")) or host_matches(host, NOT_A_COMPANY):
                    continue
                key = host.removeprefix("www.")
                if key in out:
                    continue
                out[key] = Finding(source="web_search", external_id=key, name=(res.get("title") or key)[:300],
                                   website=f"{urlsplit(url).scheme}://{host}/", url=url,
                                   snippet=(res.get("content") or "")[:1000],
                                   country=(task.get("countries") or [None])[0] if len(task.get("countries") or []) == 1 else None)
        return list(out.values())
