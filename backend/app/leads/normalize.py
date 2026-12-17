"""Normalisation used for duplicate detection and suppression."""
import hashlib
import re
import unicodedata
from urllib.parse import urlsplit

import phonenumbers

_LEGAL = re.compile(
    r"\b(pvt|private|ltd|limited|llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|plc|gmbh|ag|sa|sas|sarl|"
    r"srl|spa|bv|nv|pty|fze|fzco|fzc|llp|lp|ab|oy|as|kft|sro|sp z o o|ltda|eirl|cia|sdn bhd|bhd|pte|tbk|pt|jsc|ojsc|ooo)\b\.?"
)


def normalize_domain(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip().lower()
    if "://" not in v:
        v = "http://" + v
    host = urlsplit(v).hostname or ""
    host = host.rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or len(host) > 253:
        return None
    return host


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    # Drop accents but keep non-Latin scripts (Arabic, Cyrillic...)
    s = "".join(ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch)).lower()
    s = s.replace("&", " and ").replace(".", "")  # "S.A." -> "sa", "Pvt." -> "pvt"
    s = re.sub(r"[^\w\s]", " ", s)
    s = _LEGAL.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def fold(text: str | None) -> str:
    """Text simplified for searching: no accents, no case, Turkish dotted / dotless i as plain i.
    'İstanbul Gıda' -> 'istanbul gida', so typing 'istanbul gida' finds it on any database."""
    s = "".join(ch for ch in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.casefold().replace("ı", "i")).strip()


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    e = email.strip().lower()
    return e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None


def phone_e164(phone: str | None, region: str | None = None) -> str | None:
    if not phone:
        return None
    try:
        n = phonenumbers.parse(phone, (region or "").upper() or None)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(n):
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)


def suppression_hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()
