"""Wikidata: food, beverage, grocery and wholesale companies by country, with official websites (free).

The question names fixed industries and tells Wikidata the order to work in. The older version matched words in
every industry name, which took longer than Wikidata's 60-second limit for big countries (the United States,
Germany): Wikidata then answered "500 Internal Server Error". This one answers in a few seconds."""
import asyncio
import re

from .base import Finding

ENDPOINT = "https://query.wikidata.org/sparql"

# Industries (Wikidata ids) used by real food, drink, grocery and wholesale companies. Restaurants, fast food,
# pet food and non-food wholesale are left out on purpose.
INDUSTRIES = {
    "Q540912": "food industry", "Q2095": "food", "Q627371": "food processing", "Q2836940": "food manufacturing",
    "Q1252971": "food manufacturer", "Q107601756": "food and tobacco industry", "Q29585027": "other food products",
    "Q4899370": "beverage industry", "Q29585044": "soft drinks", "Q147538": "soft drink", "Q57262059": "beverage trading",
    "Q15888806": "food and drink", "Q8486": "coffee", "Q10302044": "coffee industry", "Q1365365": "stimulant foodstuff",
    "Q195": "chocolate", "Q21156489": "chocolate industry", "Q47505416": "confectionery",
    "Q56254772": "confectionery industry", "Q112165171": "cocoa, chocolate and confectionery",
    "Q29585019": "cocoa, chocolate and sugar confectionery", "Q274393": "bakery", "Q4498099": "bakery industry",
    "Q29584437": "bakery products", "Q220695": "wholesale", "Q112165691": "food distributor",
    "Q112165678": "wholesale dairy products", "Q107602514": "agricultural and food trade", "Q57262082": "food trade",
    "Q15825471": "food retail", "Q112165744": "general food store", "Q1295201": "grocery store", "Q180846": "supermarket",
    "Q123188307": "food stores", "Q1187656": "fast-moving consumer goods", "Q56573357": "consumer goods industry",
    "Q12216502": "consumer goods",
}

QUERY = """
SELECT DISTINCT ?c ?cLabel ?website ?industryLabel WHERE {{
  hint:Query hint:optimizer "None" .
  VALUES ?industry {{ {industries} }}
  ?c wdt:P452 ?industry .
  ?c wdt:P17 ?country .
  ?country wdt:P297 "{iso2}" .
  ?c wdt:P856 ?website .
  FILTER NOT EXISTS {{ ?c wdt:P576 ?dissolved }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,fr,es,pt,ar,mul". }}
}} LIMIT 300
"""


def build_query(iso2: str) -> str:
    return QUERY.format(iso2=iso2, industries=" ".join(f"wd:{q}" for q in INDUSTRIES))


class WikidataConnector:
    name = "wikidata"
    RETRY_PAUSE = 20.0

    def __init__(self):
        self.notes: list[str] = []

    async def _ask(self, iso2: str, ctx) -> list[dict]:
        """Ask once, and once more after a pause if Wikidata is busy or too slow."""
        last: Exception | None = None
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(self.RETRY_PAUSE)
            try:
                r = await ctx.fetcher.api("GET", ENDPOINT, delay=2.0, timeout=90, retries=0,
                                          params={"query": build_query(iso2), "format": "json"},
                                          headers={"Accept": "application/sparql-results+json"})
                return r.json()["results"]["bindings"]
            except Exception as e:  # 500 (their 60-second limit), 429, timeout, not JSON
                last = e
        raise last or RuntimeError("no answer")

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        out: dict[str, Finding] = {}
        countries = [c for c in task.get("countries") or [] if re.fullmatch(r"[A-Z]{2}", c)]
        failed: list[str] = []
        for iso2 in countries:
            try:
                rows = await self._ask(iso2, ctx)
            except Exception:
                failed.append(iso2)
                continue
            for b in rows:
                qid = b["c"]["value"].rsplit("/", 1)[-1]
                name = b.get("cLabel", {}).get("value", "")
                if not name or re.fullmatch(r"Q\d+", name):
                    continue
                if qid in out:
                    continue
                out[qid] = Finding(source="wikidata", external_id=qid, name=name, website=b["website"]["value"], country=iso2,
                                   url=b["c"]["value"], snippet=f"Industry: {b.get('industryLabel', {}).get('value', '')}")
        if failed and len(failed) == len(countries):
            raise RuntimeError(f"Wikidata was too busy to answer for {', '.join(failed)}. It will be tried again next run")
        if failed:
            self.notes.append(f"Wikidata was too busy for {', '.join(failed)}; tried again next run")
        return list(out.values())
