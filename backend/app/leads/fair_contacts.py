"""Fair contacts: people KJS met at a trade fair (badge scans from our own stand, business cards, matchmaking meetings).

These are the only fair VISITOR details we may hold: the visitor gave them to us and agreed to be contacted. A row
without a "yes" in the consent column is refused, never stored. Each lead keeps a note saying when, where and how
consent was given, so it can be shown if anyone asks (GDPR / DPDP).

Input: the CSV a badge scanner app or a typed-up card list gives (first row = headers, the names below are matched
case-insensitively). Each row becomes a lead through service.ingest, so duplicates, the Block list and opt-outs work
exactly as for leads the agent finds.
"""
import csv
import hashlib
import io
from datetime import datetime, timezone
from functools import lru_cache

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import service
from .models import Activity, Evidence
from .schemas import LeadIn

SOURCE = "fair_contact"
MAX_ROWS = 2000
METHODS = {"badge_scan": "badge scan at our stand", "business_card": "business card", "meeting": "fair meeting"}
CONSENT_YES = {"yes", "y", "true", "1", "agreed", "opt-in", "opt in", "consent", "ja", "oui", "sí", "si"}
COLUMNS = {  # our field -> header names scanner apps and people use
    "company": ("company", "company name", "organisation", "organization", "firm", "business"),
    "name": ("name", "full name", "contact", "contact name", "person"),
    "first": ("first name", "firstname", "given name"),
    "last": ("last name", "lastname", "surname", "family name"),
    "role": ("role", "job title", "title", "position", "designation"),
    "email": ("email", "e-mail", "email address", "mail"),
    "phone": ("phone", "mobile", "telephone", "tel", "whatsapp", "phone number", "mobile number"),
    "country": ("country", "country code"),
    "website": ("website", "web", "url", "site"),
    "consent": ("consent", "opt in", "opt-in", "agreed to contact", "may contact", "marketing consent", "gdpr consent"),
    "notes": ("notes", "note", "comments", "interest", "interested in"),
}
PURCHASING_WORDS = ("purchas", "procure", "buyer", "sourcing", "import")
MANAGEMENT_WORDS = ("owner", "director", "ceo", "md", "managing", "founder", "president", "general manager", "partner")


@lru_cache(maxsize=1)
def _country_names() -> dict[str, str]:
    """{"nigeria": "NG", "ng": "NG", ...} from the phone library's own country names (no extra package)."""
    import phonenumbers
    from phonenumbers.geocoder import _region_display_name
    out = {}
    for code in phonenumbers.SUPPORTED_REGIONS:
        out[code.lower()] = code
        try:
            name = _region_display_name(code, "en")
        except Exception:
            name = ""
        if name:
            out[name.lower()] = code
    out |= {"uae": "AE", "usa": "US", "uk": "GB", "ksa": "SA", "england": "GB", "korea": "KR", "russia": "RU"}
    return out


def country_code(value: str) -> str | None:
    v = " ".join(value.split()).strip(" .").lower()
    if not v:
        return None
    return _country_names().get(v)


def department_of(role: str) -> str | None:
    r = role.lower()
    if any(w in r for w in PURCHASING_WORDS):
        return "purchasing"
    if any(w in r for w in MANAGEMENT_WORDS):
        return "management"
    return None


def read_csv(text: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    headers = [h.strip().lower() for h in rows[0]]
    index = {f: next((headers.index(a) for a in names if a in headers), None) for f, names in COLUMNS.items()}
    if index["company"] is None:
        raise ValueError("The first row needs a 'Company' column.")
    if index["consent"] is None:
        raise ValueError("The first row needs a 'Consent' column (yes = the person agreed to be contacted).")
    if len(rows) - 1 > MAX_ROWS:
        raise ValueError(f"At most {MAX_ROWS} rows in one file. Please split it.")
    return [{f: (r[i].strip() if i is not None and i < len(r) else "") for f, i in index.items()} for r in rows[1:]]


def import_rows(db: Session, *, fair: str, method: str, text: str, user_id: str) -> dict:
    """Save each consenting row as a lead. Returns {"added", "merged", "skipped": [{"row", "reason"}]}."""
    fair = " ".join(fair.split())[:60]
    rows = read_csv(text)
    today = datetime.now(timezone.utc).date().isoformat()
    added = merged = 0
    skipped: list[dict] = []
    for n, r in enumerate(rows, start=2):  # row 1 = headers
        if r["consent"].strip().lower() not in CONSENT_YES:
            skipped.append({"row": n, "reason": "no consent to be contacted"})
            continue
        if not r["company"]:
            skipped.append({"row": n, "reason": "no company"})
            continue
        if not (r["email"] or r["phone"]):
            skipped.append({"row": n, "reason": "no email or phone"})
            continue
        country = country_code(r["country"]) if r["country"] else None
        name = r["name"] or " ".join(p for p in (r["first"], r["last"]) if p)
        who = (r["email"] or r["phone"] or r["company"]).strip().lower()
        key = f"{SOURCE}:{fair.lower()}:{hashlib.sha256(who.encode()).hexdigest()[:24]}"
        how = METHODS.get(method, "fair contact")
        try:
            item = LeadIn(
                external_key=key, source=SOURCE, kind="prospect", name=r["company"][:300],
                website=r["website"] or None, country=country,
                contacts=[{"name": name[:200] or None, "role": r["role"][:200] or None,
                           "department": department_of(r["role"]) if r["role"] else None,
                           "email": r["email"][:254] or None, "email_badge": "likely" if r["email"] else None,
                           "phone": r["phone"][:40] or None, "phone_badge": "likely" if r["phone"] else None}],
                snippet=f"Met at {fair} ({how}); agreed to be contacted",
                description=r["notes"][:2000] or None)
        except ValidationError as e:
            skipped.append({"row": n, "reason": "bad value: " + "; ".join(x["msg"] for x in e.errors()[:2])})
            continue
        result = service.ingest(db, item)
        if result in ("added", "merged"):
            company_id = db.scalar(select(Evidence.company_id).where(Evidence.external_key == key))
            db.add(Activity(company_id=company_id, user_id=user_id, type="note",
                            body=f"Consent to be contacted: given at {fair} ({how}), imported {today}."))
            added += result == "added"
            merged += result == "merged"
        elif result == "seen":
            skipped.append({"row": n, "reason": "already imported"})
        else:  # suppressed (opted out earlier) / blocked (customer, competitor...) / skipped
            skipped.append({"row": n, "reason": {"suppressed": "opted out earlier", "blocked": "on the Block list"}
                            .get(result, result)})
    db.commit()
    return {"added": added, "merged": merged, "skipped": skipped[:100], "skipped_count": len(skipped)}
