"""News and buy-request feeds (RSS / Atom): buy-lead sites, tender portals and news sites that publish a feed.
(Google Alerts feeds are closed to programs by google.com/robots.txt, and the agent always follows robots.txt.)

The team adds feed links to a search task. An item is kept only when it mentions a wanted product AND either asks
to buy (a buy request) or is a tender. The linked page is not read as a company website (it is usually a news site
or a marketplace); it is kept as the evidence link. Emails and phones are read by rules from the item's own text.
"""
import hashlib
import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urljoin, urlsplit

from ..pipeline.classify import classify, count
from ..pipeline.extract import find_emails, find_phones
from .base import Finding

# A buy request ("RFQ", "looking for supplier") is classify.DEMAND_PHRASES; these mark a public tender. "Tender" alone
# is also a word for soft food ("tender coconut water"), so it counts only in a tender phrase.
TENDER_PHRASES = ["invitation to bid", "invitation for bid", "request for proposal", "rfp", "procurement notice", "call for bids", "expression of interest",
                  "appel d'offres", "licitación", "licitacion", "ausschreibung", "gara d'appalto", "ihale"]
TENDER_RE = re.compile(
    r"\be-?tenders?\b|\btenders?\s*[:–—]|\btenders? - |\btenders? (?:no\.?|number|notice|ref|reference|id|document|for|invited|are invited|is invited|"
    r"closing|opening|due|deadline|portal)\b|\binvit\w* (?:\w+ ){0,3}tenders?\b|\b(?:sealed|open|public|online|limited) "
    r"tenders?\b|\btender(?:ing)? (?:process|procedure)\b", re.I)
MAX_ITEMS_PER_FEED = 200


def _key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def _plain(s: str | None) -> str:
    """Feed text often carries HTML (Google Alerts puts <b> around the matched words)."""
    s = re.sub(r"<[^>]+>", " ", html.unescape(s or ""))
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def real_link(link: str) -> str:
    """Google Alerts wraps every link: https://www.google.com/url?...&url=<the real page>."""
    p = urlsplit(link)
    if (p.hostname or "").endswith("google.com") and p.path == "/url":
        target = (parse_qs(p.query).get("url") or parse_qs(p.query).get("q") or [""])[0]
        if target.startswith(("http://", "https://")):
            return target
    return link


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _best_link(links: list[tuple[str, str]]) -> str:
    """The item's own page: Atom rel="alternate" (or no rel), never its comments feed or an attachment."""
    for rel, href in links:
        if href and rel in ("", "alternate"):
            return href
    return ""


def parse_feed(body: bytes, base_url: str = "") -> list[dict]:
    """Items of an RSS 2.0 or Atom feed: [{title, link, text}]. Empty when it is not a feed.
    The fetcher caps the size (5 MB), and Python's XML parser refuses entity-expansion bombs."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    items = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        title = text = ""
        links: list[tuple[str, str]] = []
        for child in el:
            name = _local(child.tag)
            if name == "title":
                title = _plain("".join(child.itertext()))
            elif name == "link":
                links.append(((child.get("rel") or "").lower(), (child.get("href") or (child.text or "")).strip()))
            elif name in ("description", "summary", "content") and not text:
                text = _plain("".join(child.itertext()))
        # A relative link ("/news/123") is read against the feed's own address; anything not http(s) is dropped.
        link = real_link(urljoin(base_url, _best_link(links))) if _best_link(links) else ""
        if not link.lower().startswith(("http://", "https://")):
            link = ""
        if title or text:
            items.append({"title": title[:500], "link": link[:1000], "text": text[:5000]})
        if len(items) >= MAX_ITEMS_PER_FEED:
            break
    return items


def item_to_finding(item: dict, task: dict, feed_url: str, region: str | None) -> Finding | None:
    text = f"{item['title']}\n{item['text']}"
    cls = classify(text, task)
    if "excluded keyword" in cls.reasons or (task.get("products") and not cls.products):
        return None
    tender = count(text, TENDER_PHRASES) > 0 or bool(TENDER_RE.search(text))
    if not (tender or cls.demand):
        return None  # news about the product, not someone who wants to buy it
    return Finding(source="news_feeds", external_id=_key(item["link"] or feed_url, item["title"]),
                   name=(item["title"] or item["text"])[:300], kind="tender" if tender else "active_demand",
                   url=item["link"] or feed_url, snippet=item["text"][:1000] or None,
                   requirement=text.strip()[:2000], emails=sorted(find_emails(text)),
                   phones=sorted(find_phones(text, region)), country=region)


class FeedConnector:
    name = "news_feeds"

    def __init__(self):
        self.notes: list[str] = []

    async def find(self, task: dict, ctx) -> list[Finding]:
        self.notes = []
        region = (task.get("countries") or [None])[0] if len(task.get("countries") or []) == 1 else None
        out: list[Finding] = []
        read = skipped = 0
        for url in task.get("feed_urls") or []:
            p = urlsplit(url)
            if (p.hostname or "").endswith("google.com") and p.path.startswith("/alerts/"):
                self.notes.append(f"Google Alerts feeds can't be read: google.com/robots.txt closes them to programs. "
                                  f"Use a news site's or tender portal's own feed instead: {url}"[:300])
                continue
            page = await ctx.fetcher.get(url)
            if page is None:
                self.notes.append(f"Feed not available (blocked, robots.txt or error): {url}"[:300])
                continue
            items = parse_feed(page.body, getattr(page, "url", None) or url)
            if not items:
                self.notes.append(f"Not an RSS / Atom feed: {url}"[:300])
                continue
            read += len(items)
            for item in items:
                if f := item_to_finding(item, task, url, region):
                    out.append(f)
                else:
                    skipped += 1
        if read:
            self.notes.append(f"{read} feed items read, {len(out)} buy requests or tenders for the wanted products, "
                              f"{skipped} other news left out")
        return out
