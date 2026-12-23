"""Runs one search task: collect -> filter -> read websites -> extract -> verify -> package leads."""
import asyncio
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from ..connectors import CONNECTORS
from ..connectors.base import Finding
from ..safety.denylist import host_matches, is_junk_host
from .ai import usage_note
from .classify import classify
from .contacts import DEPT_RANK, Person, best_first, department_of_email, department_of_title, find_people
from .find_site import DEFERRED, SiteFinder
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
    # What happened to everything found: notes from the source, companies dropped (reason -> count) and, filled in
    # after sending, what the website did with the leads (added, review, merged...).
    details: dict = field(default_factory=dict)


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


def finding_key_original(f: Finding) -> str:
    """The key of a map shop before a website was found for it (its own map id)."""
    return f"{f.source}:{f.external_id}"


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


def _drop(drops: Counter | None, reason: str) -> None:
    if drops is not None:
        drops[reason] += 1
    return None


async def enrich(f: Finding, task: dict, ctx, drops: Counter | None = None) -> dict | None:
    """The lead for one finding, or None when it is dropped (the reason is counted in `drops`)."""
    pages: list[Extracted] = []
    junk_site = bool(f.website) and is_junk_host(urlsplit(f.website).hostname)
    if f.website and not junk_site:
        pages = await read_website(f, ctx)
    company_domain = domain_of(pages[0].url) if pages else domain_of(f.website)

    text = "\n".join([f.name, f.snippet or "", f.requirement or ""] + [p.title + "\n" + p.description + "\n" + p.text for p in pages])
    cls = classify(text, task)
    verdict = await ctx.ai.judge_page(text, task) if ctx.ai.available and pages else None

    if "excluded keyword" in cls.reasons:
        return _drop(drops, "excluded_keyword")
    matches = (verdict.matches_task and verdict.is_company) if verdict else cls.matches
    if f.source in ("web_search", "wikidata") and not matches:
        # Search results are noisy and Wikidata lists whole industries: keep only company sites that mention the
        # wanted products.
        if junk_site:
            return _drop(drops, "junk_site")
        return _drop(drops, "site_unreadable" if f.website and not pages else "product_not_found")
    if f.source == "web_search" and not pages:
        return _drop(drops, "junk_site" if junk_site else "site_unreadable")
    buyer_type = (verdict.buyer_type if verdict and verdict.buyer_type != "other" else None) or cls.buyer_type or f.buyer_hint
    wanted_types = set(task.get("buyer_types") or [])
    if buyer_type == "manufacturer" and wanted_types and not wanted_types & {"manufacturer", "brand"}:
        return _drop(drops, "competitor")  # likely a competitor, not a buyer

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

    # Named people with their job title: read by rules from every page, plus any extra names the AI saw.
    people: dict[str, Person] = {}
    for p in pages:
        for person in find_people(p.text, f.country):
            people.setdefault(person.name.lower(), person)
    if verdict:
        for vp in verdict.people:
            if vp.role and vp.name.lower() not in people:
                people[vp.name.lower()] = Person(vp.name, vp.role, department_of_title(vp.role))
    by_email = {p.email: p for p in people.values() if p.email}
    by_phone = {p.phone: p for p in people.values() if p.phone}
    linked: set[str] = set()

    def with_person(c: dict, person: Person | None) -> dict:
        if person:
            c.update(name=person.name, role=person.role, department=person.department or c.get("department"))
            linked.add(person.name.lower())
        return c

    contacts = []
    # Own-domain emails first, then the most useful departments (purchasing before info@), then the most repeated.
    ranked = sorted(email_pages, key=lambda e: (not (company_domain and e.endswith("@" + company_domain)),
                                                DEPT_RANK.get(by_email[e].department if e in by_email else department_of_email(e) or "", 9),
                                                -email_pages[e], e))
    for e in ranked[:8]:
        badge = await ctx.verifier.email_badge(e, company_domain, email_pages[e])
        if badge:
            contacts.append(with_person({"email": e, "email_badge": badge, "department": department_of_email(e)}, by_email.get(e)))
    for ph in sorted(phone_seen, key=lambda x: (x not in by_phone, x not in whatsapp, -phone_seen[x]))[:5]:
        ptype, _ = ctx.verifier.phone_info(ph)
        if ptype is None:
            continue
        contacts.append(with_person({"phone": ph, "phone_type": ptype, "whatsapp": ph in whatsapp,
                                     "phone_badge": ctx.verifier.phone_badge(ph in whatsapp, bool(pages), phone_seen[ph])},
                                    by_phone.get(ph)))
    if not any(c.get("email") for c in contacts) and company_domain and await ctx.verifier.domain_accepts_mail(company_domain):
        contacts.append({"email": f"info@{company_domain}", "email_badge": "guessed", "department": "general"})
    # People with no email or phone of their own are still sent: "MD: Jane Doe" tells sales whom to ask for.
    for key, person in people.items():
        if key not in linked:
            contacts.append({"name": person.name, "role": person.role, "department": person.department})
    contacts = best_first(contacts)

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
    name = f.name if f.source in ("osm", "wikidata", "directory_pages", "trade_fairs") else (company_name_from(first) if first else "") or f.name
    requirement = f.requirement or (verdict.requirement if verdict else None)
    kind = f.kind
    if kind == "prospect" and requirement and (cls.demand or (verdict and verdict.requirement)):
        kind = "active_demand"
    social = dict(f.social)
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
    """on_lead(lead) is awaited as soon as each lead is ready, so it can be sent at once instead of at the end.
    Every company found is accounted for: each report's details say why companies were dropped."""
    result = RunResult()
    if hasattr(ctx.ai, "take_usage"):
        ctx.ai.take_usage()  # count AI use from this run only
    findings: list[Finding] = []
    reports: dict[str, SourceReport] = {}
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
        notes = list(getattr(conn, "notes", None) or [])
        if notes:
            rep.details["notes"] = notes
        rep.finished_at = now_iso()
        result.reports.append(rep)
        reports.setdefault(src, rep)

    drops: dict[str, Counter] = defaultdict(Counter)  # source -> reason -> count

    # De-duplicate, drop blocked and recently processed, then cap the work per run.
    unique: dict[str, Finding] = {}
    for f in findings:
        d = domain_of(f.website)
        if (d and host_matches(d, blocked_domains)) or normalize_name(f.name) in blocked_names:
            drops[f.source]["blocked"] += 1
            continue
        k = finding_key(f)
        if k in unique:
            drops[f.source]["duplicate"] += 1
            continue
        unique[k] = f
    todo = []
    for k, f in unique.items():
        if ctx.store.recently_processed(k, ctx.cfg.recheck_days):
            drops[f.source]["already_checked"] += 1
        else:
            todo.append(f)
    todo.sort(key=lambda f: (f.kind == "prospect", not (f.emails or f.phones), not f.website))
    cap = task.get("max_companies_per_run") or 30
    for f in todo[cap:]:
        drops[f.source]["next_run"] += 1  # not marked as processed: the next run picks them up
    todo = todo[:cap]

    # Shops from the map with no website, phone or email: find their website first (chain's site, or a web search).
    finder = SiteFinder(ctx, ctx.cfg.max_site_lookups)
    ready: list[Finding] = []
    seen_keys: set[str] = set()
    resolved: set[str] = set()  # map shops that got a website from the look-up
    for f in todo:
        if finder.needs_lookup(f):
            site = await finder.find(f)
            if site == DEFERRED:
                drops[f.source]["next_run"] += 1
                continue
            if site:
                if (d := domain_of(site)) and host_matches(d, blocked_domains):
                    ctx.store.mark_processed(finding_key(f), False)
                    drops[f.source]["blocked"] += 1
                    continue
                f.website = site
                resolved.add(finding_key_original(f))
                if f.brand:  # the chain's head office, not this one store
                    f.snippet = " · ".join(x for x in (f.snippet, f"store found: {f.name}, {f.address or f.city or ''}".rstrip(", ")) if x)
                    f.name, f.address = f.brand, None
        k = finding_key(f)
        if k in seen_keys or (finding_key_original(f) in resolved and ctx.store.recently_processed(k, ctx.cfg.recheck_days)):
            # e.g. several stores of one chain: the chain's website is read once
            ctx.store.mark_processed(f"{f.source}:{f.external_id}", False)
            drops[f.source]["same_company"] += 1
            continue
        seen_keys.add(k)
        ready.append(f)
    if (note := finder.note()) and "osm" in reports:
        reports["osm"].details.setdefault("notes", []).append(note)
    ctx.log(f"Task {task['id']}: {len(findings)} found, {len(unique)} unique, {len(ready)} to process")

    sem = asyncio.Semaphore(ctx.cfg.concurrency)

    async def one(f: Finding):
        async with sem:
            try:
                lead = await enrich(f, task, ctx, drops[f.source])
            except Exception as e:
                log.warning("Enrich failed for %s: %s", f.name, e)
                drops[f.source]["error"] += 1
                return None
            ctx.store.mark_processed(finding_key(f), bool(lead and any(c.get("email_badge") not in (None, "guessed", "dead") or c.get("phone") for c in lead["contacts"])))
            if finding_key_original(f) in resolved:
                ctx.store.mark_processed(finding_key_original(f), bool(lead))  # the map entry itself, too
        # Hand over outside the semaphore: a slow website must not keep workers from reading the next company.
        if lead and on_lead:
            try:
                await on_lead(lead)
            except Exception as e:  # sending problems must not stop the run; the lead stays in the outbox
                log.warning("Could not hand over lead %s: %s", f.name, e)
        return lead

    result.leads = [l for l in await asyncio.gather(*(one(f) for f in ready)) if l]
    take = getattr(ctx.ai, "take_usage", None)
    note = usage_note(take()) if take else None
    if note and result.reports:  # which AI models answered this run (and which were at their limit)
        result.reports[0].details.setdefault("notes", []).append(note)
    for src, counts in drops.items():
        if src in reports and (c := {k: v for k, v in counts.items() if v}):
            reports[src].details["dropped"] = dict(sorted(c.items(), key=lambda kv: -kv[1]))
    return result
