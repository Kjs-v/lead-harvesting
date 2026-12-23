"""Who is who on a company's pages: the department of each email, and named people with their job title.

Rules only (no AI), in several languages. Like extract.py, nothing here invents a contact: a person is kept only when
their name and title are on the page, and an email or phone is linked to them only when it is printed next to them.
"""
import re
import unicodedata
from dataclasses import dataclass

from .extract import find_emails, find_phones

# Most useful department for KJS first: sales should call purchasing before anyone else.
DEPARTMENTS = ("purchasing", "management", "sales", "general")
DEPT_RANK = {d: i for i, d in enumerate(DEPARTMENTS)}

# Words in the part of an email before the @ (split on . _ - + and digits).
EMAIL_WORDS = {
    "purchasing": {"purchase", "purchases", "purchasing", "procurement", "buying", "buyer", "buyers", "import", "imports",
                   "importing", "sourcing", "einkauf", "achat", "achats", "compras", "compra", "acquisti", "acquisto",
                   "satinalma", "inkoop", "zakupy", "supplychain", "category"},
    "management": {"md", "ceo", "coo", "director", "directors", "gm", "owner", "management", "president", "chairman",
                   "founder", "direction", "directeur", "gerencia", "gerente", "geschaeftsfuehrung", "gf", "direzione",
                   "boardroom", "board", "mdoffice"},
    "sales": {"sales", "export", "exports", "vertrieb", "ventes", "ventas", "vendite", "commercial", "commerciale", "trade",
              "marketing", "orders", "order", "kam", "bd", "bizdev"},
    "general": {"info", "contact", "contacts", "office", "hello", "enquiry", "enquiries", "inquiry", "inquiries", "admin",
                "mail", "reception", "support", "service", "general", "team", "hq", "kontakt", "contacto", "contato",
                "contatti", "bonjour", "hola"},
}

# Job titles -> department. Checked in this order, so "Purchase Director" is purchasing and "Export Director" is sales;
# only titles with neither (CEO, Managing Director) are management.
TITLE_RULES: list[tuple[str, re.Pattern]] = [
    ("purchasing", re.compile(
        r"purchas\w*|procurement|\bbuyer\b|\bbuying\b|sourcing|import(?:s)? manager|head of import|category manager|"
        r"supply chain|einkauf\w*|eink[aä]ufer\w*|achats?\b|acheteu[rs]e?|\bcompras?\b|comprador\w*|acquisti|"
        r"satın ?alma|satin ?alma|inkoop|inkoper|zakup\w*|مشتريات", re.I)),
    ("sales", re.compile(
        r"key account|\bkam\b|\bsales\b|\bexport\b|business development|commercial|vertrieb\w*|\bventes?\b|\bventas\b|"
        r"vendite|marketing|account manager|\bsatış\b|\bsatis\b", re.I)),
    ("management", re.compile(
        r"managing director|\bm\.?d\.?\b|\bceo\b|chief executive|\bcoo\b|chief operating|general manager|\bg\.?m\.?\b|"
        r"\bowner\b|co-?founder|\bfounder\b|\bpresident\b|chairman|chairperson|\bdirector\b|managing partner|proprietor|"
        r"gesch[aä]ftsf[uü]hrer\w*|inhaber\w*|vorstand|directeur g[eé]n[eé]ral|\bg[eé]rant\b|\bpdg\b|"
        r"director general|gerente general|\bgerente\b|amministratore delegato|genel m[uü]d[uü]r|"
        r"المدير العام|مدير عام|الرئيس التنفيذي", re.I)),
]

HONORIFIC = r"(?:Mr|Mrs|Ms|Miss|Dr|Prof|Eng|Herr|Frau|M|Mme|Mlle|Sr|Sra|Sig|Sig\.ra|Sheikh|Shri|Smt)\.?"
NAME_WORD = r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+(?:-[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’]+)?"
PARTICLE = r"(?:de|da|del|der|den|di|do|dos|du|el|al|bin|ibn|la|le|van|von|y)"
NAME_RE = re.compile(rf"^(?:{HONORIFIC}\s+)?({NAME_WORD}(?:\s+(?:{PARTICLE}\s+)?{NAME_WORD}){{1,3}})$")
# Capitalised words that are not people's names (page headings, company words, places, titles).
NOT_NAME_WORDS = {
    "about", "us", "our", "team", "contact", "contacts", "the", "and", "for", "with", "sales", "export", "import",
    "purchase", "purchasing", "procurement", "manager", "director", "managing", "general", "head", "chief", "officer",
    "company", "group", "limited", "ltd", "llc", "inc", "gmbh", "sarl", "sa", "srl", "bv", "plc", "pty", "co",
    "trading", "foods", "food", "products", "coffee", "tea", "beverages", "international", "global", "services",
    "department", "office", "management", "board", "leadership", "home", "news", "privacy", "policy", "terms",
    "customer", "service", "key", "account", "business", "development", "marketing", "president", "founder", "owner",
    "street", "road", "avenue", "city", "phone", "email", "mail", "fax", "mobile", "tel", "address", "read", "more",
    "view", "profile", "learn", "click", "here", "welcome", "meet", "member", "members", "partner", "partners",
    "einkauf", "vertrieb", "kontakt", "geschäftsführer", "geschaftsfuhrer", "inhaber", "achats", "compras", "ventas",
}
# A job title names a person's position, not just a department: "Purchase Manager" is a title, "Purchase Department",
# "Sales Office" or "Sales & Marketing" is not (those are headings, and the line next to them is a place or a product).
PERSON_TITLE = re.compile(
    r"manager|director|\bhead\b|chief|officer|\bceo\b|\bcoo\b|\bcfo\b|\bm\.?d\.?\b|\bg\.?m\.?\b|\bowner\b|founder|"
    r"president|chairman|chairperson|managing partner|\bbuyer\b|purchaser|executive|coordinator|specialist|proprietor|"
    r"supervisor|\bkam\b|leiter|leiterin|gesch[aä]ftsf[uü]hrer|inhaber|vorstand|eink[aä]ufer|responsable|directeur|"
    r"directrice|g[eé]rant|\bpdg\b|acheteu[rs]e?|\bjefe\b|\bjefa\b|gerente|comprador|amministratore|responsabile|"
    r"m[uü]d[uü]r|uzman|inkoper|manager|مدير|الرئيس", re.I)
TITLE_MAX_WORDS = 6
# Words in names that are not people: products, places and business words that come up next to job titles.
NOT_NAME_WORDS |= {
    "rice", "spices", "spice", "basmati", "premium", "quality", "solutions", "logistics", "valley", "branch", "store",
    "shop", "market", "supermarket", "centre", "center", "house", "brand", "brands", "export", "imports", "exports",
    "fresh", "organic", "natural", "dairy", "bakery", "sweets", "snacks", "chocolate", "biscuits", "wafers", "beverage",
    "drinks", "juice", "water", "oil", "sugar", "flour", "halal", "kosher", "industries", "industry", "factory",
    "warehouse", "distribution", "distributors", "wholesale", "retail", "trade", "traders", "enterprises", "holding",
    "holdings", "corporation", "corp", "north", "south", "east", "west", "central", "free", "zone", "port", "airport",
    "new", "york", "hong", "kong", "united", "kingdom", "states", "emirates", "arabia", "republic", "africa", "europe",
    "asia", "middle", "region", "regional", "head", "our", "your", "all", "contact", "us",
}
# Shared mailboxes that are never one person's, even when printed right under a name.
SHARED_MAILBOX = {
    "quality", "qa", "qc", "hr", "careers", "career", "jobs", "job", "recruitment", "admin", "support", "help",
    "accounts", "account", "finance", "billing", "invoice", "invoices", "marketing", "press", "media", "pr", "export",
    "exports", "import", "imports", "orders", "order", "enquiry", "enquiries", "inquiry", "inquiries", "office",
    "hello", "contact", "contacts", "team", "service", "services", "customerservice", "customercare", "care", "webmaster",
    "noreply", "no-reply", "legal", "compliance", "it", "logistics", "shipping", "operations", "ops", "reception",
    "mail", "email", "feedback", "complaints", "privacy", "security", "web", "online", "shop", "store",
}


def _personal(email: str) -> bool:
    """Not a department or shared mailbox, so it can belong to one person."""
    local = email.split("@", 1)[0].lower().split("+")[0]
    words = {w for w in re.split(r"[._\-\d]+", local) if w} | {re.sub(r"[._\-\d]+", "", local)}
    return not department_of_email(email) and not (words & SHARED_MAILBOX)


SEPARATORS = re.compile(r"\s+[-–—|·•]\s+|[:,;()/|–—]|\s{2,}")


@dataclass
class Person:
    name: str
    role: str
    department: str | None
    email: str | None = None
    phone: str | None = None


def department_of_email(email: str) -> str | None:
    """'purchase@x.com' -> purchasing, 'md@' -> management, 'sales@' -> sales, 'info@' -> general.
    A personal address ('john.smith@') has no department: None."""
    local = email.split("@", 1)[0].lower().split("+")[0]
    words = {w for w in re.split(r"[._\-\d]+", local) if w} | {re.sub(r"[._\-\d]+", "", local)}
    for dept in DEPARTMENTS:
        if words & EMAIL_WORDS[dept]:
            return dept
    return None


def department_of_title(title: str | None) -> str | None:
    if not title:
        return None
    for dept, rx in TITLE_RULES:
        if rx.search(title):
            return dept
    return None


def _clean_name(part: str) -> str | None:
    part = re.sub(r"\s+", " ", part).strip(" .\t'\"“”‘’")
    if not 4 <= len(part) <= 60:
        return None
    m = NAME_RE.match(part)
    if not m:
        return None
    name = m.group(1)
    words = [w.lower() for w in name.split()]
    if any(w in NOT_NAME_WORDS for w in words):
        return None
    return name


def _title_in(part: str) -> str | None:
    """The part itself when it reads like a job title (short and matching a title rule)."""
    part = re.sub(r"\s+", " ", part).strip(" .\t")
    if (2 <= len(part) <= 70 and len(part.split()) <= TITLE_MAX_WORDS and PERSON_TITLE.search(part)
            and department_of_title(part) and not find_emails(part)):
        return part
    return None


def _name_and_title(line: str) -> tuple[str | None, str | None]:
    """'John Smith – Purchase Manager', 'CEO: Jane Doe', 'Jane Doe (CEO)' -> (name, title)."""
    parts = [p for p in SEPARATORS.split(line) if p and p.strip()]
    name = title = None
    for p in parts:
        if name is None and (n := _clean_name(p)):
            name = n
        elif title is None and (t := _title_in(p)):
            title = t
    return name, title


def _fold(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(ch))


def _matches_name(email: str, name: str) -> bool:
    """The email is built from this person's name: whole name parts only ('john.smith@', 'jsmith@', 'smith.j@',
    'johnsmith@'), never a piece inside another word (Mark is not 'marketing@', Dan is not 'jordan@')."""
    local = _fold(email.split("@", 1)[0]).split("+")[0]
    parts = [p for p in re.split(r"[^a-z]+", _fold(name)) if len(p) >= 2]
    if not parts:
        return False
    tokens = {t for t in re.split(r"[._\-\d]+", local) if t}
    first, last = parts[0], parts[-1]
    joined = re.sub(r"[._\-\d]+", "", local)
    shapes = {first + last, first[0] + last, first + last[0], last + first, last + first[0]}
    return bool(tokens & set(parts)) or joined in shapes


def find_people(text: str, region: str | None = None, limit: int = 10) -> list[Person]:
    """Named people with their job title, read line by line. Handles a name and title on one line, or on two lines
    next to each other (the usual team-page card). An email or phone is linked to a person only when it is printed
    within a few lines of them, and only when it is clearly theirs (the only one there, or it carries their name)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    # Pass 1: where each person's card starts and ends (name line .. title line).
    cards: list[tuple[int, int, str, str]] = []  # (first line, last line, name, title)
    used: set[int] = set()
    for i, line in enumerate(lines):
        if len(line) > 160 or i in used:
            continue
        name, title = _name_and_title(line)
        first = last = i
        if title and not name:
            for j in (i - 1, i + 1):
                if 0 <= j < len(lines) and j not in used and len(lines[j]) <= 60 and (n := _clean_name(lines[j])):
                    name, first, last = n, min(i, j), max(i, j)
                    break
        if name and title:
            cards.append((first, last, name, title))
            used.update(range(first, last + 1))
    # Pass 2: a person's email / phone is printed on the few lines after their card, before the next card starts.
    found: dict[str, Person] = {}
    for k, (first, last, name, title) in enumerate(cards):
        if name.lower() in found:
            continue
        stop = min(last + 4, cards[k + 1][0] if k + 1 < len(cards) else len(lines))
        window = "\n".join(lines[first:stop])
        emails = sorted(find_emails(window))
        own = [e for e in emails if _matches_name(e, name) and _personal(e)]
        email = own[0] if len(own) == 1 else (emails[0] if len(emails) == 1 and _personal(emails[0]) else None)
        phones = sorted(find_phones(window, region))
        phone = phones[0] if len(phones) == 1 else None
        found[name.lower()] = Person(name=name, role=title[:120], department=department_of_title(title), email=email,
                                     phone=phone)
        if len(found) >= limit:
            break
    # Personal emails elsewhere on the page that carry a found person's name ('j.smith@') belong to them.
    all_emails = find_emails(text)
    for p in found.values():
        if p.email is None:
            own = [e for e in all_emails if _matches_name(e, p.name) and _personal(e)]
            if len(own) == 1:
                p.email = own[0]
    return list(found.values())


def best_first(contacts: list[dict]) -> list[dict]:
    """Purchasing contacts first, then management, sales, general; named people before unnamed within each.
    A guessed email (info@ + the website's domain, never seen anywhere) always comes last."""
    return sorted(contacts, key=lambda c: (c.get("email_badge") == "guessed",
                                           DEPT_RANK.get(c.get("department") or "", len(DEPARTMENTS)), not c.get("name")))
