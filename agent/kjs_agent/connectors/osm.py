"""OpenStreetMap: wholesalers, distributors and supermarkets in the task's cities (free, worldwide)."""
from .base import Finding

NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Main public server first, then a public mirror if it is busy.
OVERPASS_SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def tags_for(buyer_types: list[str]) -> list[tuple[str, ...]]:
    """What to ask the map for. Single shops (delis, mini-markets) only when the task asks for "retailer";
    for "retail_chain", only supermarkets that belong to a chain (they carry a brand)."""
    tags: list[tuple[str, ...]] = [("shop", "wholesale")]
    if not buyer_types or "retailer" in buyer_types:
        tags.append(("shop", "supermarket"))
    elif "retail_chain" in buyer_types:
        tags.append(("shop", "supermarket", '["brand"]'))
    if "importer" in buyer_types or "distributor" in buyer_types:
        tags += [("office", "import_export"), ("office", "distributor")]
    return tags


def build_query(area: dict, tags: list[tuple[str, ...]], limit: int = 300) -> str:
    if area.get("osm_type") == "relation":
        sel, head = "(area.a)", f"area({3600000000 + int(area['osm_id'])})->.a;"
    else:
        s, n, w, e = area["boundingbox"]
        sel, head = f"({s},{w},{n},{e})", ""
    parts = "".join(f'nwr["{t[0]}"="{t[1]}"]{t[2] if len(t) > 2 else ""}["name"]{sel};' for t in tags)
    return f"[out:json][timeout:60];{head}({parts});out tags center {limit};"


SOCIAL_TAGS = {"facebook": "https://www.facebook.com/", "instagram": "https://www.instagram.com/",
               "twitter": "https://x.com/", "linkedin": "https://www.linkedin.com/company/"}


def social_from_tags(t: dict) -> dict[str, str]:
    out = {}
    for net, base in SOCIAL_TAGS.items():
        v = (t.get(f"contact:{net}") or t.get(net) or "").strip()
        if not v:
            continue
        if v.lower().startswith(("http://", "https://")):
            out[net] = v
        elif "." in v.split("/")[0]:   # "facebook.com/name", "www.instagram.com/name"
            out[net] = "https://" + v.lstrip("/")
        else:                          # a bare handle: "name", "@name"
            out[net] = base + v.lstrip("@/")
    return out


def buyer_hint_for(t: dict) -> str | None:
    if t.get("shop") == "wholesale":
        return "wholesaler"
    if t.get("shop") == "supermarket":
        return "retail_chain" if (t.get("brand") or t.get("brand:wikidata")) else "retailer"
    if t.get("office") == "import_export":
        return "importer"
    if t.get("office") == "distributor":
        return "distributor"
    return None


def parse_elements(elements: list[dict], fallback_country: str | None, fallback_city: str) -> list[Finding]:
    out = []
    for e in elements:
        t = e.get("tags") or {}
        if not t.get("name"):
            continue
        website = t.get("website") or t.get("contact:website") or t.get("url") or t.get("brand:website") or t.get("operator:website")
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
            buyer_hint=buyer_hint_for(t), social=social_from_tags(t),
            # Only a real chain: a brand, or an operator that Wikidata knows. A plain operator ("Smith Family Pty Ltd")
            # is often just the owner of one shop.
            brand=t.get("brand") or (t.get("operator") if t.get("operator:wikidata") else None) or None,
            brand_wikidata=next((q for q in (t.get("brand:wikidata"), t.get("operator:wikidata")) if q and q.startswith("Q")), None),
        ))
    return out


class OSMConnector:
    name = "osm"

    def __init__(self):
        self.notes: list[str] = []

    async def _overpass(self, q: str, ctx) -> list[dict]:
        """Ask each Overpass server in turn. A busy server can answer "200 OK" with an HTML error page or a
        timeout remark instead of data: that counts as a failure too, and the next server is tried."""
        reasons: list[str] = []
        for server in OVERPASS_SERVERS:
            try:
                r = await ctx.fetcher.api("POST", server, delay=2.0, retries=1, data={"data": q}, timeout=90)
                data = r.json()
                if data.get("error"):  # e.g. "Your queries are permanently banned from overpass-api.de..." with 200 OK
                    raise RuntimeError(f"{server.split('/')[2]} refused: {str(data['error'])[:160]}")
                remark = str(data.get("remark") or "")
                if "runtime error" in remark.lower() or "timed out" in remark.lower():
                    raise RuntimeError(f"Overpass: {remark[:200]}")
                return data.get("elements", [])
            except Exception as e:  # network error, 5xx, not JSON, server-side timeout
                why = str(e) if isinstance(e, RuntimeError) else f"{server.split('/')[2]}: {type(e).__name__}"
                reasons.append(why[:200])
                ctx.log(f"OpenStreetMap server {server} failed: {why}")
        raise RuntimeError("all OpenStreetMap servers failed (" + "; ".join(reasons) + ")")

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        out: list[Finding] = []
        locations = task.get("locations") or []
        if not locations:
            self.notes.append("Map search skipped: this task has no cities. Add cities (one per line) in Edit to use it")
            return out
        failed: list[str] = []
        last_reason = ""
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
                last_reason = str(e)
                ctx.log(f"OpenStreetMap: skipped {loc}: {type(e).__name__}: {e}"[:300])
                continue
            country = (area.get("address") or {}).get("country_code")
            out += parse_elements(elements, country, loc.split(",")[0].strip())
        if failed and len(failed) < len(locations):
            self.notes.append(f"Map servers busy, skipped: {', '.join(failed)}"[:300])
        if locations and len(failed) == len(locations):
            raise RuntimeError(f"OpenStreetMap failed for every city: {', '.join(failed)}. {last_reason}"[:600])
        return out
