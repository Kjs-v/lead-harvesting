"""Stress test for the KJS Leads website API (backend). Run it against a TEST copy, never production data:

    python stress/run_stress.py --url http://127.0.0.1:8097 --token <admin token> --secret <agent secret> [--leads 20000]

It acts like the agent (signed bulk sends) and like many salespeople (list, search, filters, details, alerts, export)
at the same time, and prints timings (p50/p95/p99 in milliseconds) and error counts for each scenario.
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import random
import statistics
import time
from datetime import datetime, timedelta, timezone

import httpx

COUNTRIES_FEW = ["AE", "SA", "GB", "DE", "NG", "EG", "AU", "MA", "TR", "MX"]
# --global: importing countries across every region
COUNTRIES_GLOBAL = [
    "AE", "SA", "QA", "KW", "OM", "BH", "JO", "LB", "IQ", "IR", "IL", "TR", "EG", "MA", "DZ", "TN", "LY", "SD",
    "NG", "GH", "CI", "SN", "CM", "KE", "TZ", "UG", "ET", "ZA", "AO", "MZ", "ZW", "ZM",
    "GB", "IE", "DE", "FR", "NL", "BE", "ES", "PT", "IT", "PL", "CZ", "RO", "GR", "SE", "NO", "DK", "FI", "AT", "CH", "UA", "RU",
    "US", "CA", "MX", "GT", "CO", "PE", "CL", "AR", "EC", "DO", "JM",
    "PK", "BD", "LK", "NP", "MY", "SG", "ID", "PH", "TH", "VN", "MM", "KH", "CN", "HK", "TW", "KR", "JP", "KZ", "UZ",
    "AU", "NZ", "FJ", "PG",
]
PRODUCTS_ALL = ["instant coffee", "agglomerated instant coffee", "spray-dried instant coffee", "wafers", "biscuits", "chocolate"]
PRODUCTS_COFFEE = ["Agglomerated Instant Coffee", "Spray-Dried Instant Coffee"]
COUNTRIES, PRODUCTS = COUNTRIES_FEW, PRODUCTS_ALL  # set from the command line in main()
TYPES = ["importer", "distributor", "wholesaler", "retail_chain", "brand"]
SYL = ["ka", "lo", "mi", "ze", "ru", "ta", "no", "vi", "sa", "be", "qu", "do", "fe", "gi", "ho", "ju", "xo", "pa", "we", "yi"]
rng = random.Random(42)


def word(n: int = 3) -> str:
    return "".join(rng.choice(SYL) for _ in range(n))


def make_lead(i: int, prefix: str) -> dict:
    """A unique, realistic-looking lead (random names, so the duplicate check really has to work)."""
    country = COUNTRIES[i % len(COUNTRIES)]
    name = f"{word().title()} {word(2).title()} {rng.choice(['Trading', 'Foods', 'Imports', 'Distribution', 'Group'])} {i}"
    dom = f"{prefix}{i}-{word(2)}.example"
    kind = "active_demand" if i % 50 == 0 else "prospect"
    contacts = [] if i % 7 == 0 else [{"email": f"buy@{dom}", "email_badge": "likely"}]
    return {"external_key": f"{prefix}:{i}", "source": rng.choice(["osm", "wikidata", "web_search"]), "kind": kind,
            "name": name, "website": f"https://{dom}/", "country": country, "city": word().title(),
            "buyer_type": rng.choice(TYPES), "products": rng.sample(PRODUCTS, rng.choice([1, 2])), "units": ["unit1"],
            "evidence_url": f"https://{dom}/contact", "contacts": contacts,
            "requirement": f"Looking for supplier of {rng.choice(PRODUCTS).lower()}, 1 x 40ft container" if kind == "active_demand" else None}


class Stats:
    def __init__(self, name: str):
        self.name, self.ms, self.errors, self.codes = name, [], 0, {}

    def add(self, ms: float, code: int) -> None:
        self.ms.append(ms)
        self.codes[code] = self.codes.get(code, 0) + 1
        if code >= 400 and code not in (401, 422):
            self.errors += 1

    def line(self, seconds: float | None = None) -> str:
        if not self.ms:
            return f"{self.name:42} no requests"
        q = statistics.quantiles(self.ms, n=100) if len(self.ms) > 1 else [self.ms[0]] * 99
        rate = f"{len(self.ms) / seconds:7.1f}/s" if seconds else " " * 9
        return (f"{self.name:42} n={len(self.ms):6} {rate}  p50={q[49]:7.0f}  p95={q[94]:7.0f}  p99={q[98]:7.0f}"
                f"  max={max(self.ms):7.0f}  errors={self.errors}  codes={dict(sorted(self.codes.items()))}")


class Api:
    def __init__(self, url: str, token: str, secret: str):
        self.url, self.secret = url.rstrip("/"), secret
        self.client = httpx.AsyncClient(base_url=self.url, timeout=120, headers={"Authorization": f"Bearer {token}"},
                                        limits=httpx.Limits(max_connections=200, max_keepalive_connections=200))

    def _sign(self, method: str, path: str, raw: bytes, ts: int, secret: str | None = None) -> str:
        msg = f"{ts}.{method}.{path}.{hashlib.sha256(raw).hexdigest()}".encode()
        return hmac.new((secret or self.secret).encode(), msg, hashlib.sha256).hexdigest()

    async def agent(self, path: str, body, stats: Stats | None = None, secret: str | None = None):
        raw = json.dumps(body).encode()
        ts = int(time.time())
        h = {"X-Agent-Timestamp": str(ts), "X-Agent-Signature": self._sign("POST", path, raw, ts, secret),
             "Content-Type": "application/json", "Authorization": ""}
        t = time.perf_counter()
        r = await self.client.post(path, content=raw, headers=h)
        if stats:
            stats.add((time.perf_counter() - t) * 1000, r.status_code)
        return r

    async def get(self, path: str, stats: Stats, **params):
        t = time.perf_counter()
        try:
            r = await self.client.get(path, params=params)
            stats.add((time.perf_counter() - t) * 1000, r.status_code)
            return r
        except httpx.HTTPError:
            stats.add((time.perf_counter() - t) * 1000, 599)
            return None


async def grow(api: Api, total: int, batch: int, prefix: str, checkpoints: list[int]) -> list[str]:
    """Scenario 1: one agent sends leads in batches while the database grows. Reports per-lead cost by size."""
    out, done, start = [], 0, time.perf_counter()
    window = Stats("ingest")
    while done < total:
        n = min(batch, total - done)
        r = await api.agent("/internal/agent/leads", {"leads": [make_lead(done + j, prefix) for j in range(n)]}, window)
        res = r.json().get("results", {}) if r.status_code == 200 else {}
        bad = [v for v in res.values() if v not in ("added", "merged")]
        done += n
        if bad[:1]:
            out.append(f"   unexpected results at {done}: {bad[:3]}")
        if done in checkpoints or done == total:
            per_lead = statistics.mean(window.ms) / batch
            out.append(f"  {done:6} leads in DB  batch of {batch}: p50={statistics.median(window.ms):6.0f} ms "
                       f"max={max(window.ms):6.0f} ms  ≈ {per_lead:5.1f} ms per lead  errors={window.errors}")
            window = Stats("ingest")
    out.append(f"  total {total} leads in {time.perf_counter() - start:.0f} s")
    return out


async def users(api: Api, n_users: int, seconds: float, label: str) -> list[Stats]:
    """Scenario 3: n salespeople clicking around at once (lists, search, filters, details, alerts, agent badge)."""
    kinds = {k: Stats(f"{label}: {k}") for k in ("list", "search", "filters", "date today", "detail", "alerts poll", "agent badge")}
    ids: list[int] = []
    r = await api.get("/api/leads", Stats("warm"), limit=200)
    if r is not None and r.status_code == 200:
        ids = [c["id"] for c in r.json()["items"]]
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    stop = time.perf_counter() + seconds

    async def one_user(u: int):
        local = random.Random(u)
        while time.perf_counter() < stop:
            pick = local.random()
            if pick < 0.30:
                await api.get("/api/leads", kinds["list"], category=local.choice(["prospect", "active_demand", "needs_contact"]),
                              offset=local.choice([0, 0, 50, 500]), limit=50)
            elif pick < 0.45:
                await api.get("/api/leads", kinds["search"], q=local.choice(["trading", "coffee", "kalo", "buy@", "imports 12"]), limit=50)
            elif pick < 0.60:
                await api.get("/api/leads", kinds["filters"], country=local.choice(COUNTRIES), product="coffee",
                              min_score=local.choice([0, 40, 70]), sort=local.choice(["score", "newest"]), limit=50)
            elif pick < 0.70:
                await api.get("/api/leads", kinds["date today"], found_from=today, sort="newest", limit=50)
            elif pick < 0.82 and ids:
                await api.get(f"/api/leads/{local.choice(ids)}", kinds["detail"])
            elif pick < 0.94:
                since = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
                await api.get("/api/leads", kinds["alerts poll"], sort="newest", limit=200, found_from=since)
            else:
                await api.get("/api/leads/agent-status", kinds["agent badge"])
            await asyncio.sleep(local.uniform(0.0, 0.2))  # a person (or the page timer) between clicks

    t = time.perf_counter()
    await asyncio.gather(*(one_user(u) for u in range(n_users)))
    elapsed = time.perf_counter() - t
    for s in kinds.values():
        s.elapsed = elapsed
    return list(kinds.values())


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--secret", required=True)
    ap.add_argument("--leads", type=int, default=20000)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--products", choices=["coffee", "all"], default="all",
                    help="coffee = only Agglomerated and Spray-Dried Instant Coffee")
    ap.add_argument("--global-countries", action="store_true", help="spread leads over ~90 countries in every region")
    a = ap.parse_args()
    global COUNTRIES, PRODUCTS
    COUNTRIES = COUNTRIES_GLOBAL if a.global_countries else COUNTRIES_FEW
    PRODUCTS = PRODUCTS_COFFEE if a.products == "coffee" else PRODUCTS_ALL
    print(f"Fake leads: products={PRODUCTS}, {len(COUNTRIES)} countries", flush=True)
    api = Api(a.url, a.token, a.secret)
    pr = lambda *x: print(*x, flush=True)

    pr(f"\n=== 1. Agent sends {a.leads} leads in batches of 200 (database grows) ===")
    cps = [1000, 2000, 5000, 10000, 15000, 20000, 30000, 50000]
    for line in await grow(api, a.leads, 200, "s1", [c for c in cps if c <= a.leads]):
        pr(line)

    pr("\n=== 2. Four agents send at the same time (4 x 1000 leads, batches of 50) ===")
    st = Stats("4 agents, batch 50")
    t = time.perf_counter()

    async def agent_k(k):
        for b in range(20):
            await api.agent("/internal/agent/leads", {"leads": [make_lead(b * 50 + j, f"s2a{k}") for j in range(50)]}, st)
    await asyncio.gather(*(agent_k(k) for k in range(4)))
    pr(st.line(time.perf_counter() - t))

    for n in (10, 25, 50):
        pr(f"\n=== 3. {n} people using the Leads pages at once for {a.seconds:.0f} s ===")
        for s in await users(api, n, a.seconds, f"{n} users"):
            pr(s.line(getattr(s, "elapsed", None)))

    pr(f"\n=== 4. 25 people using the pages WHILE the agent sends 2000 leads ===")
    ing = Stats("agent send during use (batch 50)")

    async def background_agent():
        for b in range(40):
            await api.agent("/internal/agent/leads", {"leads": [make_lead(b * 50 + j, "s4") for j in range(50)]}, ing)
    t = time.perf_counter()
    res = await asyncio.gather(users(api, 25, a.seconds, "25 users + agent"), background_agent())
    for s in res[0]:
        pr(s.line(getattr(s, "elapsed", None)))
    pr(ing.line(time.perf_counter() - t))

    pr("\n=== 5. Big reads at full size ===")
    for label, params in [("CSV export, everything", {}), ("CSV export, coffee only", {"product": "coffee"})]:
        st = Stats(label)
        r = await api.get("/api/leads/export.csv", st, **params)
        size = len(r.content) / 1e6 if r is not None else 0
        pr(st.line() + f"  size={size:.1f} MB")
    st = Stats("5 exports at once")
    t = time.perf_counter()
    await asyncio.gather(*(api.get("/api/leads/export.csv", st) for _ in range(5)))
    pr(st.line(time.perf_counter() - t))
    st = Stats("reports page")
    for _ in range(5):
        await api.get("/api/leads/reports", st)
    pr(st.line())
    st = Stats("last page of a long list (offset)")
    total = (await api.get("/api/leads", Stats("x"), limit=1)).json()["total"]
    for _ in range(5):
        await api.get("/api/leads", st, offset=max(0, total - 50), limit=50, category="prospect")
    pr(st.line() + f"  (total prospects+others={total})")

    pr("\n=== 6. Abuse and limits ===")
    r = await api.agent("/internal/agent/leads", {"leads": [make_lead(900000 + j, "s6") for j in range(201)]})
    pr(f"  201 leads in one request (limit 200): HTTP {r.status_code}  (expect 422)")
    big = make_lead(900500, "s6")
    big["name"] = "X" * 5000
    r = await api.agent("/internal/agent/leads", {"leads": [big]})
    pr(f"  5000-character company name: HTTP {r.status_code}  (expect 422)")
    r = await api.client.post("/internal/agent/leads", content=b"x" * 20_000_000, headers={"Authorization": ""})
    pr(f"  20 MB unsigned body: HTTP {r.status_code}  (expect 401/413)")
    st = Stats("200 requests with a wrong signature")
    await asyncio.gather(*(api.agent("/internal/agent/leads", {"leads": []}, st, secret="wrong" * 13) for _ in range(200)))
    pr(st.line() + "  (all should be 401)")
    st = Stats("200 requests with a wrong admin token")
    bad = httpx.AsyncClient(base_url=api.url, headers={"Authorization": "Bearer wrong"}, timeout=60)
    t = time.perf_counter()

    async def bad_get():
        t0 = time.perf_counter()
        rr = await bad.get("/api/leads")
        st.add((time.perf_counter() - t0) * 1000, rr.status_code)
    await asyncio.gather(*(bad_get() for _ in range(200)))
    pr(st.line(time.perf_counter() - t) + "  (all should be 401)")
    await bad.aclose()
    # Race: 10 agents claim tasks at the same moment; each due task must be handed out exactly once.
    task = {"name": "stress race", "products": ["instant coffee"], "units": ["unit1"], "countries": ["AE"], "sources": ["wikidata"],
            "min_score": 40}
    tids = []
    for i in range(5):
        rr = await api.client.post("/api/leads/tasks", json={**task, "name": f"stress race {i}"})
        tids.append(rr.json()["id"])
    claims = await asyncio.gather(*(api.agent("/internal/agent/claim-tasks", {}) for _ in range(10)))
    got = [t["id"] for c in claims if c.status_code == 200 for t in c.json()["tasks"] if t["id"] in tids]
    pr(f"  10 agents claim at once: 5 tasks handed out {len(got)} times, duplicates={len(got) - len(set(got))}, "
       f"errors={sum(c.status_code != 200 for c in claims)}  (expect 5, 0, 0)")
    for tid in tids:
        await api.client.delete(f"/api/leads/tasks/{tid}")
    await api.client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
