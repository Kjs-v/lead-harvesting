"""OpenStreetMap: wholesalers, distributors and supermarkets in the task's cities (free, worldwide)."""
from .base import Finding

NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Main public server first, then a public mirror if it is busy.
OVERPASS_SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def tags_for(buyer_types: list[str]) -> list[tuple[str, str]]:
    tags = [("shop", "wholesale")]
    if not buyer_types or "retail_chain" in buyer_types or "retailer" in buyer_types:
        tags.append(("shop", "supermarket"))
    if "importer" in buyer_types or "distributor" in buyer_types:
        tags += [("office", "import_export"), ("office", "distributor")]
    return tags


def build_query(area: dict, tags: list[tuple[str, str]], limit: int = 300) -> str:
    if area.get("osm_type") == "relation":
        sel, head = "(area.a)", f"area({3600000000 + int(area['osm_id'])})->.a;"
    else:
        s, n, w, e = area["boundingbox"]
        sel, head = f"({s},{w},{n},{e})", ""
    parts = "".join(f'nwr["{k}"="{v}"]["name"]{sel};' for k, v in tags)
    return f"[out:json][timeout:60];{head}({parts});out tags center {limit};"


def parse_elements(elements: list[dict], fallback_country: str | None, fallback_city: str) -> list[Finding]:
    out = []
    for e in elements:
        t = e.get("tags") or {}
        if not t.get("name"):
            continue
        website = t.get("website") or t.get("contact:website") or t.get("url")
        if website and not website.lower().startswith(("http://", "https://")):
            website = "http://" + website
        out.append(Finding(
            source="osm", external_id=f"{e['type']}/{e['id']}", name=t.get("name:en") or t["name"],
            website=website, country=(t.get("addr:country") or fallback_country or "").upper()[:2] or None,
            city=t.get("addr:city") or fallback_city,
            address=", ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street"), t.get("addr:suburb"), t.get("addr:postcode")) if x) or None,
            emails=[x for x in (t.get("email"), t.get("contact:email")) if x],
            phones=[p.strip() for x in (t.get("phone"), t.get("contact:phone"), t.get("contact:mobile")) if x for p in x.split(";")],
            url=f"https://www.openstreetmap.org/{e['type']}/{e['id']}",
            snippet=" · ".join(f"{k}={v}" for k, v in t.items() if k in ("shop", "office", "wholesale", "description"))[:500],
            buyer_hint="wholesaler" if t.get("shop") == "wholesale" else "retail_chain" if t.get("shop") == "supermarket" else None,
        ))
    return out


class OSMConnector:
    name = "osm"

    async def _overpass(self, q: str, ctx) -> list[dict]:
        """Ask each Overpass server in turn. A busy server can answer "200 OK" with an HTML error page or a
        timeout remark instead of data: that counts as a failure too, and the next server is tried."""
        last: Exception | None = None
        for server in OVERPASS_SERVERS:
            try:
                r = await ctx.fetcher.api("POST", server, delay=2.0, retries=1, data={"data": q}, timeout=90)
                data = r.json()
                remark = str(data.get("remark") or "")
                if "runtime error" in remark.lower() or "timed out" in remark.lower():
                    raise RuntimeError(f"Overpass: {remark[:200]}")
                return data.get("elements", [])
            except Exception as e:  # network error, 5xx, not JSON, server-side timeout
                last = e
                ctx.log(f"OpenStreetMap server {server} failed: {type(e).__name__}")
        raise RuntimeError(f"all OpenStreetMap servers failed ({type(last).__name__})")

    async def find(self, task: dict, ctx) -> list[Finding]:
        out: list[Finding] = []
        locations = task.get("locations") or []
        failed: list[str] = []
        for loc in locations:
            try:  # one city failing must not lose the others
                r = await ctx.fetcher.api("GET", NOMINATIM, delay=1.1, params={"q": loc, "format": "jsonv2", "limit": 1, "addressdetails": 1})
                hits = r.json()
                if not hits:
                    ctx.log(f"OpenStreetMap: place not found: {loc}")
                    continue
                area = hits[0]
                elements = await self._overpass(build_query(area, tags_for(task.get("buyer_types") or [])), ctx)
            except Exception as e:
                failed.append(loc)
                ctx.log(f"OpenStreetMap: skipped {loc}: {type(e).__name__}: {e}"[:300])
                continue
            country = (area.get("address") or {}).get("country_code")
            out += parse_elements(elements, country, loc.split(",")[0].strip())
        if locations and len(failed) == len(locations):
            raise RuntimeError(f"OpenStreetMap failed for every city: {', '.join(failed)}"[:500])
        return out
