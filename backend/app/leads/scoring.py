"""Lead score (0-100) with human-readable reasons. See architecture section 11."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

USABLE = {"verified", "likely", "unconfirmed"}
HOT_SCORE = 80  # a lead at or above this score pops up for sales (frontend alerts.ts uses the same number)


def is_hot(company) -> bool:
    return company.category == "active_demand" or (company.score or 0) >= HOT_SCORE
BUYER_TYPES_FIT = {"importer", "distributor", "wholesaler", "retail_chain"}
# Trade fairs the agent reads (agent connectors/fairs.py), by the address of their exhibitor pages.
FAIR_HOSTS = {"anuga.com": "Anuga", "ism-cologne.com": "ISM", "sialparis.com": "SIAL Paris"}


def fair_of(url: str | None) -> str | None:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.") if url else ""
    return FAIR_HOSTS.get(host)


def met_at(snippet: str | None) -> str:
    """The fair's name from a fair contact's evidence ("Met at Gulfood 2027 (badge scan...)" -> "Gulfood 2027")."""
    if not snippet or not snippet.startswith("Met at "):
        return ""
    return snippet[len("Met at "):].split(" (", 1)[0].strip()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def has_usable_contact(contacts) -> bool:
    for c in contacts:
        if c.email and c.email_badge in USABLE:
            return True
        if c.phone_e164 and c.phone_badge in USABLE:
            return True
    return False


def category_for(evidence, contacts) -> str:
    if any(e.kind in ("active_demand", "tender") for e in evidence):
        return "active_demand"
    return "prospect" if has_usable_contact(contacts) else "needs_contact"


def score_company(company, contacts, evidence, priority_countries=(), task_products=(), now=None) -> tuple[int, list[str]]:
    now = now or datetime.now(timezone.utc)
    pts, why = 0, []

    def add(n: int, reason: str) -> None:
        nonlocal pts
        pts += n
        why.append(f"{'+' if n >= 0 else ''}{n} {reason}")

    kinds = {e.kind for e in evidence}
    if "active_demand" in kinds:
        add(40, "active buy request")
    elif "tender" in kinds:
        add(35, "tender")
    else:
        add(10, "prospect")

    wanted = {p.lower() for p in task_products}
    matched = [p for p in company.products or [] if p.lower() in wanted] if wanted else list(company.products or [])
    if matched:
        add(min(20, 10 * len(matched)), "product match: " + ", ".join(sorted(set(matched))[:4]))
    if company.buyer_type in BUYER_TYPES_FIT:
        add(10, f"buyer type: {company.buyer_type}")

    email_badges = {c.email_badge for c in contacts if c.email}
    phone_badges = {c.phone_badge for c in contacts if c.phone_e164}
    if "verified" in email_badges:
        add(15, "verified email")
    elif "likely" in email_badges:
        add(8, "likely email")
    if "verified" in phone_badges or any(c.whatsapp and c.phone_badge in USABLE for c in contacts):
        add(15, "verified phone / WhatsApp")
    elif "likely" in phone_badges:
        add(8, "likely phone")
    if any(c.name and c.role for c in contacts):
        add(5, "named person with role")
    if any(c.department == "purchasing" and ((c.email and c.email_badge in USABLE) or (c.phone_e164 and c.phone_badge in USABLE))
           for c in contacts):
        add(5, "purchasing contact")

    fairs = sorted({f for e in evidence if getattr(e, "source", None) == "trade_fairs" and (f := fair_of(e.url))})
    if fairs:
        add(5, "trade fair exhibitor: " + ", ".join(fairs))
    # Someone we met at a fair who agreed to be contacted (fair_contacts.py): "Met at Gulfood 2027 (badge scan...)"
    met = sorted({met_at(e.snippet) for e in evidence if getattr(e, "source", None) == "fair_contact" and met_at(e.snippet)})
    if met:
        add(10, "met at a trade fair: " + ", ".join(met))

    if company.country and company.country in priority_countries:
        add(5, "priority country")
    if any(_aware(e.found_at) >= now - timedelta(days=30) for e in evidence if e.found_at) and kinds & {"active_demand", "tender"}:
        add(5, "recent request")

    if company.feedback == "bad":
        add(-30, "marked bad by sales")

    return max(0, min(100, pts)), why
