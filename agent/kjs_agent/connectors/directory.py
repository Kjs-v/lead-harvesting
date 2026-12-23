"""Directory pages: embassy importer lists, chamber/association member lists, trade fair exhibitor lists.

The team adds the page URLs to a search task. Works with HTML pages and PDF files.

A list is cut into one entry per company, then each entry's emails, phones and website are read from its own lines
by the same rules as everywhere else (extract.py). How it is cut:
- With AI on (Ollama), the AI says which lines belong to which company. It only gives line numbers and the company
  name as printed; it never writes an email or phone. Its answer is checked, and rules are used where it fails.
- Otherwise, rules: blank lines and numbering ("12."), and inside a block, a new company starts at a line that
  reads like a company name ("... Trading LLC", "... GmbH").
The list owner's own contacts (the embassy's or chamber's email, a phone printed on every page) are left out.
"""
import hashlib
import io
import re
from collections import Counter
from urllib.parse import urlsplit

from pypdf import PdfReader

from ..pipeline.extract import find_emails, find_phones, parse_html, same_site
from ..safety.denylist import NOT_A_COMPANY, host_matches
from .base import Finding

WEB_RE = re.compile(r"(?:https?://|www\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s,;)]*)?", re.I)
NUMBERED = re.compile(r"^\d{1,4}[.)]\s")
COMPANY_WORD = re.compile(
    r"\b(?:ltd|limited|llc|l\.l\.c|inc|corp|corporation|company|gmbh|ag|kg|sarl|s\.a\.r\.l|sas|s\.a|srl|s\.r\.l|spa|"
    r"s\.p\.a|bv|b\.v|nv|plc|pty|pvt|fze|fzco|fzc|fz-llc|est\.|establishment|trading|traders|wll|w\.l\.l|"
    r"a\.s|kft|ltda|s\.l|sl|aps|sp\. z o\.o|sdn bhd|bhd|tbk|jsc|ooo|co\.)(?![\w])\.?", re.I)
# Short endings that are also ordinary words ("Ahmed Ab Rahman", "Oy Road") count only when written as a company does.
COMPANY_WORD_CASED = re.compile(r"\b(?:AB|Oy|OY)\b")
# Small words a company name may have in lower case ("Bank of Ceylon", "Société de Boissons").
NAME_LINK_WORDS = {"of", "and", "for", "the", "de", "du", "des", "la", "le", "les", "el", "al", "y", "e", "et", "und",
                   "von", "van", "der", "den", "di", "da", "do", "dos", "das", "del", "en", "&", "a", "an", "bin", "bint"}
PHONE_RUN = re.compile(r"\+?\(?\d[\d\s().\-/]{5,}\d")
LABEL = re.compile(r"^(?:tel|tél|phone|fax|mob|mobile|cell|gsm|e-?mail|courriel|web|website|site|www|url|address|"
                   r"adresse|add|p\.?\s?o\.?\s?box|contact|whatsapp|teléfono|telefono|direcci[oó]n|products?|activity)\b", re.I)
# Lines about the list owner, not a company in the list.
OWNER_NAME = re.compile(r"\b(?:embassy|consulate|high commission|ministry|chamber of commerce|trade (?:section|commission|office)|"
                        r"commercial section|economic section|exhibitor list|page \d+|ambassade|botschaft|embajada)\b", re.I)
REPEATED_MIN = 3  # a contact printed in this many entries is the list owner's (page header / footer), not a company's


def _key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def _starts_company(line: str) -> bool:
    """A line that reads like the start of a new company entry."""
    if NUMBERED.match(line):
        return True
    if not 3 <= len(line) <= 120 or LABEL.match(line) or "@" in line or line.rstrip().endswith(":"):
        return False
    if sum(ch.isdigit() for ch in line) > len(line) / 3:
        return False
    # A name, not a sentence: "General Trading of rice and spices" describes the company above it.
    words = re.findall(r"[^\W\d_][\w'’.-]*", line)
    if any(w[0].islower() and w.lower() not in NAME_LINK_WORDS and not COMPANY_WORD.fullmatch(w) for w in words):
        return False
    return bool(COMPANY_WORD.search(line) or COMPANY_WORD_CASED.search(line))


def split_by_rules(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line ranges, one per entry. `lines` keeps blank lines as ''."""
    blocks: list[list[int]] = [[]]
    for i, line in enumerate(lines):
        if not line.strip():
            if blocks[-1]:
                blocks.append([])
            continue
        if NUMBERED.match(line.strip()) and blocks[-1]:
            blocks.append([])
        blocks[-1].append(i)
    out: list[tuple[int, int]] = []
    for block in (b for b in blocks if b):
        # Inside a block (a PDF that lost its blank lines), a company-name line starts a new entry only once the
        # current entry already has a contact: an address line such as "Near Trading Post Road", printed before
        # the contacts, does not cut a company in two. A line about the list owner always starts its own piece.
        # After a header about the list owner (it has no contact of its own), the first company line starts an entry.
        first, has_contact = block[0], _has_contact(lines[block[0]])
        owner_piece = bool(OWNER_NAME.search(lines[block[0]]))
        for i in block[1:]:
            line = lines[i].strip()
            if OWNER_NAME.search(line) or ((has_contact or owner_piece) and _starts_company(line)):
                out.append((first, i - 1))
                first, has_contact, owner_piece = i, _has_contact(line), bool(OWNER_NAME.search(line))
            else:
                has_contact = has_contact or _has_contact(line)
        out.append((first, block[-1]))
    return out


def _has_contact(line: str) -> bool:
    """An email, a website or a phone-shaped run of 7+ digits. Address numbers ("Plot 12, Sector 18, Noida 201301")
    are not a contact."""
    if "@" in line or WEB_RE.search(line):
        return True
    return any(sum(ch.isdigit() for ch in m) >= 7 for m in PHONE_RUN.findall(line))


def _owner_host(source_url: str) -> str:
    return (urlsplit(source_url).hostname or "").lower().removeprefix("www.")


def _is_owner_domain(domain: str, owner: str) -> bool:
    domain = domain.lower().removeprefix("www.")
    return bool(owner) and (domain == owner or domain.endswith("." + owner) or owner.endswith("." + domain))


def entries_to_findings(lines: list[str], ranges: list[tuple[int, int, str | None]], source_url: str,
                        region: str | None) -> list[Finding]:
    """One Finding per entry with contacts. Contacts always come from the entry's own lines, read by rules."""
    owner = _owner_host(source_url)
    raw = []
    for first, last, ai_name in ranges:
        entry = [l.strip() for l in lines[first:last + 1] if l.strip()]
        if not entry:
            continue
        joined = "\n".join(entry)
        emails = sorted(e for e in find_emails(joined) if not _is_owner_domain(e.rsplit("@", 1)[1], owner))
        phones = sorted(find_phones(joined, region))
        sites = [w if w.lower().startswith("http") else "http://" + w for w in WEB_RE.findall(joined)]
        sites = [s for s in sites if not host_matches(urlsplit(s).hostname, NOT_A_COMPANY)
                 and not _is_owner_domain(urlsplit(s).hostname or "", owner)]
        name = ai_name or re.sub(r"^\d{1,4}[.)]\s*", "", entry[0])
        raw.append((name[:300], emails, phones, sites, joined))
    # The list owner's own contacts are printed again and again (header / footer of every page): leave them out.
    seen = Counter(c for _, emails, phones, _, _ in raw for c in {*emails, *phones})
    repeated = {c for c, n in seen.items() if n >= REPEATED_MIN}
    out = []
    for name, emails, phones, sites, joined in raw:
        emails = [e for e in emails if e not in repeated]
        phones = [p for p in phones if p not in repeated]
        if not (emails or phones or sites):
            continue
        if "@" in name or len(name) < 2 or LABEL.match(name) or OWNER_NAME.search(name):
            continue
        out.append(Finding(source="directory_pages", external_id=_key(source_url, name.lower()), name=name,
                           website=sites[0] if sites else None, emails=emails, phones=phones, url=source_url,
                           snippet=joined[:1000], country=region))
    return out


def blocks_from_text(text: str, source_url: str, region: str | None) -> list[Finding]:
    """Rules only: split a list document into entries and keep those with contact details."""
    lines = text.splitlines()
    return entries_to_findings(lines, [(a, b, None) for a, b in split_by_rules(lines)], source_url, region)


def _chunks(lines: list[str], size: int) -> list[tuple[int, int]]:
    """(start, end) windows of about `size` lines for the AI, cut at blank lines so an entry is not split in two."""
    out, start = [], 0
    while start < len(lines):
        end = min(len(lines), start + size)
        if end < len(lines):
            blank = next((i for i in range(end, max(start + size // 2, start + 1), -1) if not lines[i - 1].strip()), None)
            end = blank or end
        out.append((start, end))
        start = end
    return out


async def split_with_ai(lines: list[str], ai, max_chunks: int) -> tuple[list[tuple[int, int, str | None]], int]:
    """Entry ranges from the AI where it gives a usable answer, rules elsewhere. Returns (ranges, chunks the AI did)."""
    ranges: list[tuple[int, int, str | None]] = []
    used = 0
    for n, (start, end) in enumerate(_chunks(lines, 120)):
        part = lines[start:end]
        got = await ai.split_list(part) if n < max_chunks else None
        if got:
            used += 1
            ranges += [(start + a, start + b, None) for a, b in split_by_rules(part[:got[0][0]])]  # before the first
            for k, (a, b, name) in enumerate(got):
                # Lines after an entry, up to the next one: the AI often gives only the name line, so the contact
                # lines just below it are the entry's own. Rules read the gap; a piece that starts with a new
                # company name is a company the AI missed.
                nxt = got[k + 1][0] if k + 1 < len(got) else len(part)
                gap = part[b + 1:nxt]
                pieces = split_by_rules(gap)
                if pieces and not _starts_company(gap[pieces[0][0]].strip()):
                    b = b + 1 + pieces[0][1]
                    pieces = pieces[1:]
                ranges.append((start + a, start + b, name))
                gap_start = start + got[k][1] + 1
                ranges += [(gap_start + x, gap_start + y, None) for x, y in pieces]
        else:
            ranges += [(start + a, start + b, None) for a, b in split_by_rules(part)]
    return ranges, used


class DirectoryConnector:
    name = "directory_pages"

    def __init__(self):
        self.notes: list[str] = []

    async def _findings(self, text: str, url: str, region: str | None, ctx) -> list[Finding]:
        lines = text.splitlines()
        ai = getattr(ctx, "ai", None)
        if ai is not None and getattr(ai, "available", False) and hasattr(ai, "split_list"):
            ranges, used = await split_with_ai(lines, ai, ctx.cfg.ai_list_chunks)
            if used:
                self.notes.append(f"AI split {used} part(s) of {url}"[:300])
        else:
            ranges = [(a, b, None) for a, b in split_by_rules(lines)]
        return entries_to_findings(lines, ranges, url, region)

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        region = (task.get("countries") or [None])[0] if len(task.get("countries") or []) == 1 else None
        out: list[Finding] = []
        for url in task.get("directory_urls") or []:
            page = await ctx.fetcher.get(url, pdf=url.lower().endswith(".pdf"))
            if page is None:
                ctx.log(f"Directory page not available (blocked, robots.txt or error): {url}")
                continue
            if page.is_pdf:
                reader = PdfReader(io.BytesIO(page.body))
                text = "\n\n".join((p.extract_text() or "") for p in reader.pages[:200])
                out += await self._findings(text, url, region, ctx)
                continue
            ex = parse_html(page.text, page.url, region)
            out += await self._findings(ex.text, url, region, ctx)
            # Outbound links on a directory page usually point to member companies.
            seen = {f.website for f in out if f.website}
            for link, anchor in ex.links:
                host = urlsplit(link).hostname
                if same_site(link, page.url) or host_matches(host, NOT_A_COMPANY) or not anchor or len(anchor) < 3:
                    continue
                site = f"{urlsplit(link).scheme}://{host}/"
                if site in seen:
                    continue
                seen.add(site)
                out.append(Finding(source="directory_pages", external_id=_key(url, host or ""), name=anchor[:300],
                                   website=site, url=url, country=region))
        return out
