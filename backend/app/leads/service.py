"""Core lead logic: ingest from the agent, duplicate detection and merge, scoring, deletion."""
from datetime import datetime, timezone

from rapidfuzz import fuzz, process
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from . import scoring
from .config import settings
from .models import BlockEntry, Company, Contact, Evidence, SearchTask, Suppression
from .normalize import fold, normalize_domain, normalize_email, normalize_name, phone_e164, suppression_hash
from .schemas import LeadIn

BADGE_RANK = {"dead": 0, "guessed": 1, "unconfirmed": 2, "likely": 3, "verified": 4}
FUZZY_THRESHOLD = 92


def _same_contact(existing: list[Contact], c, email: str | None, phone: str | None) -> Contact | None:
    """The stored contact this incoming one is: same email or phone; otherwise the same person's name, so a
    name-only contact ("MD: Jane Doe") and a later email for Jane become one row, not two."""
    by_value = next((x for x in existing if (email and x.email == email) or (phone and x.phone_e164 == phone)), None)
    if by_value or not (c.name and c.name.strip()):
        return by_value
    name = c.name.strip().lower()
    same_name = [x for x in existing if (x.name or "").strip().lower() == name]
    if not (email or phone):
        return same_name[0] if same_name else None
    # A new email or phone may fill a name-only row, but never overwrite another email or phone of that person.
    return next((x for x in same_name if not x.email and not x.phone_e164), None)


def _best(a: str | None, b: str | None) -> str | None:
    if a is None:
        return b
    if b is None:
        return a
    return a if BADGE_RANK.get(a, 0) >= BADGE_RANK.get(b, 0) else b


def _blocked(db: Session, domain: str | None, norm_name: str, text: str) -> bool:
    entries = db.scalars(select(BlockEntry)).all()
    low = text.lower()
    for e in entries:
        v = e.value.lower().strip()
        if e.type == "domain" and domain and (domain == v or domain.endswith("." + v)):
            return True
        if e.type in ("customer", "competitor", "manufacturer"):
            if normalize_domain(v) and domain and normalize_domain(v) == domain:
                return True
            if normalize_name(v) and normalize_name(v) == norm_name:
                return True
        if e.type == "keyword" and v and v in low:
            return True
    return False


def _suppressed(db: Session, keys: list[tuple[str, str]]) -> bool:
    hashes = [suppression_hash(k, v) for k, v in keys]
    return bool(hashes) and db.scalar(select(Suppression.key_hash).where(Suppression.key_hash.in_(hashes)).limit(1)) is not None


def _find_existing(db: Session, domain, emails, phones, norm_name, country) -> tuple[Company | None, Company | None]:
    """Returns (exact match to merge into, fuzzy candidate to flag as possible duplicate)."""
    if domain:
        c = db.scalar(select(Company).where(Company.domain == domain))
        if c:
            return c, None
    conds = []
    if emails:
        conds.append(Contact.email.in_(emails))
    if phones:
        conds.append(Contact.phone_e164.in_(phones))
    if conds:
        c = db.scalar(select(Company).join(Contact).where(or_(*conds)).limit(1))
        if c:
            return c, None
    if norm_name:
        q = select(Company).where(Company.normalized_name == norm_name)
        if country:
            q = q.where(Company.country == country)
        c = db.scalar(q.limit(1))
        if c and not (c.domain and domain and c.domain != domain):
            return c, None
        if country:
            # Only id and name of up to 5000 companies in the country, compared in one fast call (rapidfuzz's C code).
            # Loading full rows and comparing in a Python loop made each saved lead slower as the database grew.
            rows = db.execute(select(Company.id, Company.normalized_name).where(
                Company.country == country, Company.normalized_name != "").limit(5000)).all()
            best = process.extractOne(norm_name, {cid: name for cid, name in rows if name},
                                      scorer=fuzz.token_sort_ratio, score_cutoff=FUZZY_THRESHOLD)
            if best:
                return None, db.get(Company, best[2])
    return None, None


def recompute(db: Session, company: Company, task: SearchTask | None = None) -> None:
    contacts = list(company.contacts)
    evidence = list(company.evidence)
    company.category = scoring.category_for(evidence, contacts)
    company.score, company.score_reasons = scoring.score_company(
        company, contacts, evidence,
        priority_countries=tuple(task.countries) if task else (),
        task_products=tuple(task.products) if task else (),
    )
    if "unit2" in (company.units or []) and datetime.now(timezone.utc).date() < settings.unit2_launch and company.nurture_until is None:
        company.nurture_until = settings.unit2_launch


def ingest(db: Session, item: LeadIn) -> str:
    """Store one lead from the agent. Idempotent per external_key. Caller commits."""
    if db.scalar(select(Evidence.id).where(Evidence.external_key == item.external_key)):
        return "seen"
    task = db.get(SearchTask, item.task_id) if item.task_id else None
    domain = normalize_domain(item.website)
    norm_name = normalize_name(item.name)
    contacts_in = []
    for c in item.contacts:
        email = normalize_email(c.email)
        phone = phone_e164(c.phone, item.country)
        # A named person with a job title is kept even without email or phone ("MD: Jane Doe" = whom to ask for).
        if email or phone or (c.name and c.name.strip() and c.role):
            contacts_in.append((c, email, phone))
    emails = [e for _, e, _ in contacts_in if e]
    phones = [p for _, _, p in contacts_in if p]

    keys = [("domain", domain)] if domain else []
    keys += [("email", e) for e in emails] + [("phone", p) for p in phones]
    if _suppressed(db, keys):
        return "suppressed"
    if _blocked(db, domain, norm_name, " ".join(filter(None, [item.name, item.snippet, item.requirement, item.description]))):
        return "blocked"

    usable = any((e and c.email_badge in scoring.USABLE) or (p and c.phone_badge in scoring.USABLE) for c, e, p in contacts_in)
    if task and task.keep_rule == "contact_only" and not usable and item.kind == "prospect":
        return "skipped"

    company, fuzzy = _find_existing(db, domain, emails, phones, norm_name, item.country)
    created = company is None
    if created:
        company = Company(name=item.name[:300], normalized_name=norm_name, domain=domain, category="prospect",
                          products=[], units=[], social_links={}, score_reasons=[],
                          possible_duplicate_of=fuzzy.id if fuzzy else None)
        db.add(company)
        db.flush()

    # Fill blanks; never overwrite what sales may already rely on.
    for attr, val in (("website", item.website), ("country", item.country), ("city", item.city), ("address", item.address),
                      ("buyer_type", item.buyer_type), ("description", item.description), ("contact_form_url", item.contact_form_url)):
        if val and not getattr(company, attr):
            setattr(company, attr, val)
    if domain and not company.domain:
        company.domain = domain
    company.search_text = fold(f"{company.name} {company.city or ''}")[:700]
    company.products = sorted({*company.products, *[p.lower() for p in item.products]})[:30]
    company.units = sorted({*company.units, *item.units})
    company.social_links = {**item.social_links, **company.social_links}

    now = datetime.now(timezone.utc)
    existing = list(company.contacts)
    for c, email, phone in contacts_in:
        match = _same_contact(existing, c, email, phone)
        if match:
            match.seen_count += 1
            if email and match.dead_reason is None:
                match.email_badge = _best(match.email_badge, c.email_badge)
            if phone and match.dead_reason is None:
                match.phone_badge = _best(match.phone_badge, c.phone_badge)
                match.whatsapp = match.whatsapp or c.whatsapp
                match.phone_type = match.phone_type or c.phone_type
            match.name = match.name or c.name
            match.role = match.role or c.role
            match.department = match.department or c.department
            match.email = match.email or email
            match.phone_e164 = match.phone_e164 or phone
            match.last_verified_at = now
        else:
            new = Contact(company=company, name=c.name, role=c.role, department=c.department, email=email,
                          email_badge=c.email_badge if email else None,
                          phone_e164=phone, phone_type=c.phone_type, phone_badge=c.phone_badge if phone else None,
                          whatsapp=c.whatsapp, last_verified_at=now)
            db.add(new)
            existing.append(new)

    was_hot = not created and not company.in_review and scoring.is_hot(company)
    db.add(Evidence(company=company, task_id=item.task_id, source=item.source, kind=item.kind, url=item.evidence_url,
                    snippet=item.snippet, requirement=item.requirement, external_key=item.external_key, found_at=now))
    db.flush()
    db.refresh(company, attribute_names=["contacts", "evidence"])
    recompute(db, company, task)

    if task and task.keep_rule == "min_score" and created and company.category == "needs_contact" and company.score < task.keep_min_score:
        db.delete(company)
        db.flush()
        return "skipped"
    if created:
        # A prospect whose buyer type the task didn't ask for (or couldn't be worked out) goes to Review, not to sales.
        # Buyer requests are never held back: someone asking to buy is worth a look whatever they are.
        wanted = set(task.buyer_types or []) if task else set()
        off_type = bool(wanted) and item.kind == "prospect" and company.buyer_type not in wanted
        company.in_review = bool(task and company.score < task.min_score) or fuzzy is not None or off_type
        if off_type:
            company.score_reasons = [*company.score_reasons,
                                     f"review: buyer type '{(company.buyer_type or 'unknown').replace('_', ' ')}' "
                                     f"is not one this task asked for ({', '.join(sorted(wanted)).replace('_', ' ')})"]
    # Pop-up for sales: a lead that just became hot, or any new buy request / tender, also from a company we know.
    if not company.in_review and scoring.is_hot(company) and (not was_hot or item.kind in ("active_demand", "tender")):
        company.alert_at = now
    return "added" if created else "merged"


def delete_company(db: Session, company: Company, reason: str = "deleted") -> None:
    """Delete a lead and remember it (hashed) so the agent never collects it again."""
    keys = [("domain", company.domain)] if company.domain else []
    for c in company.contacts:
        if c.email:
            keys.append(("email", c.email))
        if c.phone_e164:
            keys.append(("phone", c.phone_e164))
    for k, v in keys:
        h = suppression_hash(k, v)
        if not db.get(Suppression, h):
            db.add(Suppression(key_hash=h, reason=reason))
    db.delete(company)


def load_company(db: Session, company_id: int) -> Company | None:
    return db.scalar(select(Company).where(Company.id == company_id).options(selectinload(Company.contacts), selectinload(Company.evidence)))
