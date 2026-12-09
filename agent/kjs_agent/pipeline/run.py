"""Runs one search task: collect -> filter -> read websites -> extract -> verify -> package leads."""
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from ..connectors import CONNECTORS
from ..connectors.base import Finding
from ..safety.denylist import NOT_A_COMPANY, host_matches
from .classify import classify
from .extract import Extracted, company_name_from, parse_html, pick_subpages, to_e164
from .normalize import normalize_name

log = logging.getLogger("kjs_agent")
BUYER_TYPES_OUT = {"importer", "distributor", "wholesaler", "retail_chain", "retailer", "brand", "manufacturer", "horeca", "other"}


@dataclass
class SourceReport:
    task_id: int
    source: str
    started_at: str
    finished_at: str = ""
    status: str = "ok"
    found: int = 0
    new_leads: int = 0
    error: str | None = None


@dataclass
class RunResult:
    leads: list[dict] = field(default_factory=list)
    reports: list[SourceReport] = field(default_factory=list)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def domain_of(url: str | None) -> str | None:
    host = (urlsplit(url).hostname or "") if url else ""
    host = host.lower().rstrip(".").removeprefix("www.")
    return host or None


def finding_key(f: Finding) -> str:
    d = domain_of(f.website)
    return f"d:{d}" if d else f"{f.source}:{f.external_id}"


async def read_website(f: Finding, ctx) -> list[Extracted]:
    """Home page + up to N Contact/About/Team/Products pages. Polite: robots.txt and per-site delay apply."""
    region = f.country
    home = await ctx.fetcher.get(f.website)
    if home is None or home.is_pdf:
        return []
    pages = [parse_html(home.text, home.url, region)]
    for url in pick_subpages(pages[0], ctx.cfg.max_pages_per_site - 1):
        p = await ctx.fetcher.get(url)
        if p is not None and not p.is_pdf:
            pages.append(parse_html(p.text, p.url, region))
    renderer = getattr(ctx, "renderer", None)
    if renderer and not any(p.emails or p.phones or p.whatsapp for p in pages):
        pages += await read_with_browser(home.url, renderer, ctx.cfg.browser_pages, region)
    return pages


async def read_with_browser(home_url: str, renderer, budget: int, region: str | None) -> list[Extracted]:
    """Fallback for JavaScript websites: home page, then the most useful subpages, in a real browser."""
    if budget < 1:
        return []
    home = await renderer.render(home_url)
    if home is None:
        return []
    out = [parse_html(home.text, home.url, region)]
    for url in pick_subpages(out[0], budget - 1):
        if any(x.emails or x.phones or x.whatsapp for x in out):
            break  # found contacts: no need to open more pages
        p = await renderer.render(url)
        if p is not None:
            out.append(parse_html(p.text, p.url, region))
    return out


async def enrich(f: Finding, task: dict, ctx) -> dict | None:
    pages: list[Extracted] = []
    if f.website and not host_matches(urlsplit(f.website).hostname, NOT_A_COMPANY):
        pages = await read_website(f, ctx)
    company_domain = domain_of(pages[0].url) if pages else domain_of(f.website)

    text = "\n".join([f.name, f.snippet or "", f.requirement or ""] + [p.title + "\n" + p.description + "\n" + p.text for p in pages])
    cls = classify(text, task)
    verdict = await ctx.ai.judge_page(text, task) if ctx.ai.available and pages else None

    if "excluded keyword" in cls.reasons:
        return None
    matches = (verdict.matches_task and verdict.is_company) if verdict else cls.matches
    if f.source == "web_search" and not (pages and matches):
        return None  # search results are noisy: keep only real company sites that match the products
    if f.source == "wikidata" and not matches:
        return None  # broad industry lists: keep only companies whose pages mention the wanted products
    buyer_type = (verdict.buyer_type if verdict and verdict.buyer_type != "other" else None) or cls.buyer_type or f.buyer_hint
    wanted_types = set(task.get("buyer_types") or [])
    if buyer_type == "manufacturer" and wanted_types and not wanted_types & {"manufacturer", "brand"}:
        return None  # likely a competitor, not a buyer

    # ---- contacts (only what is really on the pages or in the source) ----
    email_pages: dict[str, int] = {}
    phone_seen: dict[str, int] = {}
    whatsapp: set[str] = set()
    for p in pages:
        for e in p.emails:
            email_pages[e] = email_pages.get(e, 0) + 1
        for ph in p.phones:
            phone_seen[ph] = phone_seen.get(ph, 0) + 1
        whatsapp |= p.whatsapp
    for e in f.emails:
        e = e.strip().lower()
        if "@" in e:
            email_pages[e] = email_pages.get(e, 0) + 1
    for raw in f.phones:
        if ph := to_e164(raw, f.country):
            phone_seen[ph] = phone_seen.get(ph, 0) + 1
    for ph in whatsapp:
        phone_seen[ph] = phone_seen.get(ph, 0) + 1

    contacts = []
    own_first = sorted(email_pages, key=lambda e: (not (company_domain and e.endswith("@" + company_domain)), -email_pages[e], e))
    for e in own_first[:5]:
        badge = await ctx.verifier.email_badge(e, company_domain, email_pages[e])
        if badge:
            contacts.append({"email": e, "email_badge": badge})
    for ph in sorted(phone_seen, key=lambda x: (x not in whatsapp, -phone_seen[x]))[:5]:
        ptype, _ = ctx.verifier.phone_info(ph)
        if ptype is None:
            continue
        contacts.append({"phone": ph, "phone_type": ptype, "whatsapp": ph in whatsapp,
                         "phone_badge": ctx.verifier.phone_badge(ph in whatsapp, bool(pages), phone_seen[ph])})
    if verdict:
        for person in verdict.people[:5]:
            contacts.append({"name": person.name, "role": person.role})
    if not any(c.get("email") for c in contacts) and company_domain and await ctx.verifier.domain_accepts_mail(company_domain):
        contacts.append({"email": f"info@{company_domain}", "email_badge": "guessed"})
    # Named people without email/phone are attached to the first real contact so they are not dropped.
    people = [c for c in contacts if "name" in c and "email" not in c and "phone" not in c]
    contacts = [c for c in contacts if c.get("email") or c.get("phone")]
    if people and contacts:
        contacts[0].setdefault("name", people[0]["name"])
        contacts[0].setdefault("role", people[0]["role"])

    # ---- country ----
    country = f.country
    if not country:
        for c in contacts:
            if c.get("phone"):
                country = ctx.verifier.phone_info(c["phone"])[1]
                break
    if not country and len(task.get("countries") or []) == 1:
        country = task["countries"][0]

    first = pages[0] if pages else None
    name = f.name if f.source in ("osm", "wikidata", "directory_pages") else (company_name_from(first) if first else "") or f.name
    requirement = f.requirement or (verdict.requirement if verdict else None)
    kind = f.kind
    if kind == "prospect" and requirement and (cls.demand or (verdict and verdict.requirement)):
        kind = "active_demand"
    social = {}
    for p in pages:
        for k, v in p.socials.items():
            social.setdefault(k, v)
    contact_form = next((p.url for p in pages if p.has_contact_form), None)
    products = sorted(set(cls.products) | set((verdict.products if verdict else [])))[:30]

    return {
        "external_key": f"{f.source}:{f.external_id}"[:200], "task_id": task["id"], "source": f.source, "kind": kind,
        "name": (name or f.name)[:300], "website": f"https://{company_domain}/" if pages and company_domain else f.website,
        "country": country.upper() if country else None, "city": f.city, "address": f.address,
        "buyer_type": buyer_type if buyer_type in BUYER_TYPES_OUT else None,
        "products": [p[:100] for p in products], "units": cls.units,
        "description": ((first.description if first else "") or (f.snippet or ""))[:2000] or None,
        "contact_form_url": contact_form, "social_links": social, "contacts": contacts[:20],
        "evidence_url": f.url or f.website, "snippet": (f.snippet or "")[:2000] or None,
        "requirement": requirement[:2000] if requirement else None,
    }


async def run_task(task: dict, ctx, blocked_domains: set[str] = frozenset(), blocked_names: set[str] = frozenset(),
                   on_lead=None) -> RunResult:
    """on_lead(lead) is awaited as soon as each lead is ready, so it can be sent at once instead of at the end."""
    result = RunResult()
    findings: list[Finding] = []
    for src in task.get("sources") or []:
        rep = SourceReport(task_id=task["id"], source=src, started_at=now_iso())
        conn = CONNECTORS.get(src)
        try:
            if conn is None:
                raise RuntimeError(f"unknown source {src}")
            got = await conn.find(task, ctx)
            rep.found = len(got)
            findings += got
        except Exception as e:  # one failing source must not stop the others
            rep.status, rep.error = "failed", f"{type(e).__name__}: {e}"[:1000]
            log.warning("Task %s source %s failed: %s", task["id"], src, rep.error)
        rep.finished_at = now_iso()
        result.reports.append(rep)

    # De-duplicate, drop blocked and recently processed, then cap the work per run.
    unique: dict[str, Finding] = {}
    for f in findings:
        d = domain_of(f.website)
        if (d and host_matches(d, blocked_domains)) or normalize_name(f.name) in blocked_names:
            continue
        unique.setdefault(finding_key(f), f)
    todo = [f for k, f in unique.items() if not ctx.store.recently_processed(k, ctx.cfg.recheck_days)]
    todo.sort(key=lambda f: (f.kind == "prospect", not (f.emails or f.phones), not f.website))
    todo = todo[: task.get("max_companies_per_run") or 30]
    ctx.log(f"Task {task['id']}: {len(findings)} found, {len(unique)} unique, {len(todo)} to process")

    sem = asyncio.Semaphore(ctx.cfg.concurrency)

    async def one(f: Finding):
        async with sem:
            try:
                lead = await enrich(f, task, ctx)
            except Exception as e:
                log.warning("Enrich failed for %s: %s", f.name, e)
                return None
            ctx.store.mark_processed(finding_key(f), bool(lead and any(c.get("email_badge") not in (None, "guessed", "dead") or c.get("phone") for c in lead["contacts"])))
        # Hand over outside the semaphore: a slow website must not keep workers from reading the next company.
        if lead and on_lead:
            try:
                await on_lead(lead)
            except Exception as e:  # sending problems must not stop the run; the lead stays in the outbox
                log.warning("Could not hand over lead %s: %s", f.name, e)
        return lead

    result.leads = [l for l in await asyncio.gather(*(one(f) for f in todo)) if l]
    return result
