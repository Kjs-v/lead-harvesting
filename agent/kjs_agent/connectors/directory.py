"""Directory pages: embassy importer lists, chamber/association member lists, trade fair exhibitor lists.

The team adds the page URLs to a search task. Works with HTML pages and PDF files.
"""
import hashlib
import io
import re
from urllib.parse import urlsplit

from pypdf import PdfReader

from ..pipeline.extract import find_emails, find_phones, parse_html, same_site
from ..safety.denylist import NOT_A_COMPANY, host_matches
from .base import Finding

WEB_RE = re.compile(r"(?:https?://|www\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s,;)]*)?", re.I)


def _key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def blocks_from_text(text: str, source_url: str, region: str | None) -> list[Finding]:
    """Split a list document into entries (blank-line separated) and keep those with contact details."""
    out = []
    for block in re.split(r"\n\s*\n|\n(?=\d{1,4}[.)]\s)", text):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        joined = "\n".join(lines)
        emails, phones = sorted(find_emails(joined)), sorted(find_phones(joined, region))
        sites = [w if w.lower().startswith("http") else "http://" + w for w in WEB_RE.findall(joined)]
        sites = [s for s in sites if not host_matches(urlsplit(s).hostname, NOT_A_COMPANY)]
        if not (emails or phones or sites):
            continue
        name = re.sub(r"^\d{1,4}[.)]\s*", "", lines[0])[:300]
        if "@" in name or len(name) < 2:
            continue
        out.append(Finding(source="directory_pages", external_id=_key(source_url, name.lower()), name=name,
                           website=sites[0] if sites else None, emails=emails, phones=phones, url=source_url,
                           snippet=joined[:1000], country=region))
    return out


class DirectoryConnector:
    name = "directory_pages"

    async def find(self, task: dict, ctx) -> list[Finding]:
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
                out += blocks_from_text(text, url, region)
                continue
            ex = parse_html(page.text, page.url, region)
            out += blocks_from_text(ex.text, url, region)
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
