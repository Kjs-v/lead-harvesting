"""Wikidata: food, beverage, retail and distribution companies by country, with official websites (free)."""
import re

from .base import Finding

ENDPOINT = "https://query.wikidata.org/sparql"
# Food-related industries only ("distribution" alone also matches film distribution).
INDUSTRY_RE = "food|confection|beverage|soft drink|wholesal|snack|grocer|supermarket|hypermarket|bakery|chocolate|coffee|cocoa|consumer goods|fast-moving"

QUERY = """
SELECT DISTINCT ?c ?cLabel ?website ?industryLabel WHERE {{
  ?country wdt:P297 "{iso2}" .
  ?c wdt:P17 ?country ; wdt:P856 ?website ; wdt:P452 ?industry .
  ?industry rdfs:label ?industryLabel . FILTER(LANG(?industryLabel) = "en")
  FILTER(REGEX(?industryLabel, "{industry_re}", "i"))
  FILTER NOT EXISTS {{ ?c wdt:P576 ?dissolved }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,fr,es,pt,ar,mul". }}
}} LIMIT 300
"""


class WikidataConnector:
    name = "wikidata"

    async def find(self, task: dict, ctx) -> list[Finding]:
        out: dict[str, Finding] = {}
        for iso2 in task.get("countries") or []:
            if not re.fullmatch(r"[A-Z]{2}", iso2):
                continue
            r = await ctx.fetcher.api("GET", ENDPOINT, delay=2.0, timeout=90,
                                      params={"query": QUERY.format(iso2=iso2, industry_re=INDUSTRY_RE), "format": "json"},
                                      headers={"Accept": "application/sparql-results+json"})
            for b in r.json()["results"]["bindings"]:
                qid = b["c"]["value"].rsplit("/", 1)[-1]
                name = b.get("cLabel", {}).get("value", "")
                if not name or re.fullmatch(r"Q\d+", name):
                    continue
                if qid in out:
                    continue
                out[qid] = Finding(source="wikidata", external_id=qid, name=name, website=b["website"]["value"], country=iso2,
                                   url=b["c"]["value"], snippet=f"Industry: {b.get('industryLabel', {}).get('value', '')}")
        return list(out.values())
