"""Pull contacts and facts out of web pages. Rules only, so contacts are never invented."""
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import phonenumbers
from bs4 import BeautifulSoup

EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}(?![\w-])")
OBFUSCATED_RE = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._%+-]{0,63})\s*[\[\(\{]\s*(?:at|@)\s*[\]\)\}]\s*"
    r"([A-Za-z0-9-]+(?:\s*(?:[\[\(\{]\s*(?:dot|\.)\s*[\]\)\}]|\.)\s*[A-Za-z0-9-]+)+)", re.I)
BAD_EMAIL_DOMAINS = {"example.com", "example.org", "domain.com", "email.com", "yourdomain.com", "yoursite.com", "company.com",
                     "sentry.io", "wixpress.com", "sentry-next.wixpress.com", "mysite.com", "test.com", "website.com",
                     "server.com", "mail.com", "yourcompany.com", "email.address", "address.com"}
PLACEHOLDER_LOCALS = {"name", "your", "yourname", "you", "email", "user", "username", "john.doe", "johndoe", "jane.doe",
                      "firstname.lastname", "first.last", "someone", "example"}
BAD_EMAIL_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")
SOCIAL = {"linkedin": "linkedin.com", "facebook": "facebook.com", "instagram": "instagram.com", "x": "x.com",
          "twitter": "twitter.com", "youtube": "youtube.com", "tiktok": "tiktok.com"}
SUBPAGE_WORDS = [
    # contact first: highest value
    "contact", "kontakt", "contacto", "contato", "contatti", "contactez", "nous-contacter", "iletisim", "اتصل", "تواصل",
    "about", "a-propos", "qui-sommes", "quienes-somos", "sobre", "nosotros", "chi-siamo", "uber-uns", "hakkimizda", "من-نحن",
    "team", "equipe", "management", "leadership", "board", "directors", "our-people", "ansprechpartner",
    "departments", "purchasing", "procurement", "einkauf", "achats", "compras",
    "impressum", "imprint", "legal-notice", "mentions-legales", "aviso-legal",
    "product", "produits", "productos", "produtos", "brands", "marques", "marcas", "distribution", "import",
]


@dataclass
class Extracted:
    url: str
    title: str = ""
    site_name: str = ""
    description: str = ""
    text: str = ""
    emails: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)      # E.164
    whatsapp: set[str] = field(default_factory=set)    # E.164
    socials: dict[str, str] = field(default_factory=dict)
    has_contact_form: bool = False
    links: list[tuple[str, str]] = field(default_factory=list)  # (absolute url, anchor text)


def clean_email(e: str) -> str | None:
    e = unquote(e).strip().strip(".").lower()
    if not EMAIL_RE.fullmatch(e):
        return None
    local, _, domain = e.partition("@")
    if domain in BAD_EMAIL_DOMAINS or local in PLACEHOLDER_LOCALS or e.endswith(BAD_EMAIL_SUFFIX) or re.fullmatch(r"[0-9a-f]{24,}", local):
        return None
    if re.search(r"\d+x\d*$", local):  # image names like logo@2x
        return None
    return e


def find_emails(text: str) -> set[str]:
    found = {c for m in EMAIL_RE.findall(text) if (c := clean_email(m))}
    for user, dom in OBFUSCATED_RE.findall(text):
        dom = re.sub(r"\s*(?:[\[\(\{]\s*(?:dot|\.)\s*[\]\)\}]|\.)\s*", ".", dom, flags=re.I)
        if c := clean_email(f"{user}@{dom}"):
            found.add(c)
    return found


def decode_cfemail(hexstr: str) -> str | None:
    """Cloudflare 'email protection' obfuscation."""
    try:
        data = bytes.fromhex(hexstr)
        return bytes(b ^ data[0] for b in data[1:]).decode()
    except (ValueError, IndexError, UnicodeDecodeError):
        return None


def looks_fake(national: str) -> bool:
    """Demo numbers on websites: 1234567, 123456789, 45678901, 0000000, 9876543..."""
    d = [int(c) for c in national]
    run_up = run_down = run_same = best = 1
    for a, b in zip(d, d[1:]):
        run_up = run_up + 1 if b == (a + 1) % 10 else 1
        run_down = run_down + 1 if b == (a - 1) % 10 else 1
        run_same = run_same + 1 if b == a else 1
        best = max(best, run_up, run_down, run_same)
    return best >= 6


def _ok(n: phonenumbers.PhoneNumber) -> str | None:
    if not phonenumbers.is_valid_number(n) or looks_fake(str(n.national_number)):
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)


def to_e164(raw: str, region: str | None) -> str | None:
    try:
        n = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException:
        return None
    return _ok(n)


def find_phones(text: str, region: str | None) -> set[str]:
    out = set()
    for m in phonenumbers.PhoneNumberMatcher(text[:200_000], region, leniency=phonenumbers.Leniency.VALID, max_tries=500):
        if e164 := _ok(m.number):
            out.add(e164)
    return out


def whatsapp_number(href: str) -> str | None:
    p = urlsplit(href)
    host = (p.hostname or "").lower()
    digits = None
    if host in ("wa.me", "www.wa.me"):
        digits = p.path.strip("/").split("/")[0]
    elif host.endswith("whatsapp.com"):
        digits = (parse_qs(p.query).get("phone") or [""])[0]
    digits = re.sub(r"\D", "", digits or "")
    return to_e164("+" + digits, None) if 8 <= len(digits) <= 15 else None


def parse_html(html: str, base_url: str, region: str | None = None) -> Extracted:
    soup = BeautifulSoup(html, "html.parser")
    ex = Extracted(url=base_url)
    if soup.title and soup.title.string:
        ex.title = soup.title.string.strip()[:300]
    for prop, attr in (("og:site_name", "site_name"), ("og:description", "description"), ("description", "description")):
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if tag and tag.get("content") and not getattr(ex, attr):
            setattr(ex, attr, tag["content"].strip()[:500])

    for el in soup.select("[data-cfemail]"):
        if e := decode_cfemail(el.get("data-cfemail", "")):
            if c := clean_email(e):
                ex.emails.add(c)
    ex.has_contact_form = any(f.find("textarea") for f in soup.find_all("form"))

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        low = href.lower()
        if low.startswith("mailto:"):
            if c := clean_email(href[7:].split("?")[0]):
                ex.emails.add(c)
            continue
        if low.startswith("tel:"):
            if p := to_e164(unquote(href[4:]), region):
                ex.phones.add(p)
            continue
        if "/cdn-cgi/l/email-protection#" in low:
            if (e := decode_cfemail(href.split("#", 1)[1])) and (c := clean_email(e)):
                ex.emails.add(c)
            continue
        absu = urljoin(base_url, href)
        if not absu.startswith(("http://", "https://")):
            continue
        if wa := whatsapp_number(absu):
            ex.whatsapp.add(wa)
            continue
        host = (urlsplit(absu).hostname or "").lower()
        for name, dom in SOCIAL.items():
            if (host == dom or host.endswith("." + dom)) and name not in ex.socials and urlsplit(absu).path.strip("/"):
                ex.socials[name] = absu.split("#")[0][:500]
        ex.links.append((absu.split("#")[0], a.get_text(" ", strip=True)[:100]))

    for t in soup(["script", "style", "noscript", "svg", "template"]):
        t.decompose()
    ex.text = re.sub(r"[ \t\r\f\v]+", " ", soup.get_text("\n", strip=True))[:300_000]
    ex.emails |= find_emails(ex.text)
    ex.phones |= find_phones(ex.text, region)
    return ex


def same_site(a: str, b: str) -> bool:
    ha = (urlsplit(a).hostname or "").removeprefix("www.")
    hb = (urlsplit(b).hostname or "").removeprefix("www.")
    return bool(ha) and (ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha))


def pick_subpages(ex: Extracted, limit: int) -> list[str]:
    """Contact/About/Team/Products pages on the same site, most useful first."""
    scored: dict[str, int] = {}
    for url, anchor in ex.links:
        if not same_site(url, ex.url) or url.rstrip("/") == ex.url.rstrip("/"):
            continue
        if re.search(r"\.(jpg|jpeg|png|gif|zip|mp4|docx?|xlsx?)$", url, re.I):
            continue
        hay = (unquote(urlsplit(url).path) + " " + anchor).lower()
        for rank, w in enumerate(SUBPAGE_WORDS):
            if w in hay:
                scored[url] = min(scored.get(url, 999), rank)
                break
    return sorted(scored, key=scored.get)[:limit]


def company_name_from(ex: Extracted) -> str:
    if ex.site_name:
        return ex.site_name
    parts = [p.strip() for p in re.split(r"\s[|\-–—:·]\s", ex.title) if p.strip()]
    generic = re.compile(r"^(home|homepage|accueil|inicio|welcome|bienvenue|official site|contact.*)$", re.I)
    parts = [p for p in parts if not generic.match(p)]
    return min(parts, key=len) if parts else ""
