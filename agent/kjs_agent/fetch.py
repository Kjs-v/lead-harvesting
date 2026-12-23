"""Polite HTTP fetching: robots.txt, per-site delay, size limits, safe redirects."""
import asyncio
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx
from protego import Protego

from .config import AgentConfig
from .safety.url_guard import BlockedURL, check_url


@dataclass
class Page:
    url: str
    status: int
    content_type: str
    body: bytes

    @property
    def is_pdf(self) -> bool:
        return "pdf" in self.content_type or self.body[:5] == b"%PDF-"

    @property
    def text(self) -> str:
        m = re.search(r"charset=([\w-]+)", self.content_type)
        enc = m.group(1) if m else None
        if not enc:
            head = self.body[:2048].decode("ascii", "ignore")
            m = re.search(r"<meta[^>]+charset=[\"']?([\w-]+)", head, re.I)
            enc = m.group(1) if m else "utf-8"
        try:
            return self.body.decode(enc, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class Fetcher:
    def __init__(self, cfg: AgentConfig, client: httpx.AsyncClient | None = None, guard=check_url):
        self.cfg = cfg
        self.client = client or httpx.AsyncClient(timeout=cfg.timeout_seconds, follow_redirects=False,
                                                  headers={"User-Agent": cfg.user_agent})
        self.guard = guard
        self._robots: dict[str, tuple[Protego | None, bool, float]] = {}  # origin -> (parser, allow_all, fetched_at)
        self._next_ok: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.stats = {"fetched": 0, "robots_blocked": 0, "blocked": 0, "errors": 0}

    async def close(self) -> None:
        await self.client.aclose()

    async def _wait_turn(self, host: str, delay: float) -> None:
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            wait = self._next_ok.get(host, 0) - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._next_ok[host] = time.monotonic() + delay

    async def _robots_for(self, origin: str) -> tuple[Protego | None, bool]:
        cached = self._robots.get(origin)
        if cached and time.monotonic() - cached[2] < 86400:
            return cached[0], cached[1]
        parser, allow_all = None, False
        try:
            page = await self._raw_get(origin + "/robots.txt", max_bytes=500_000, robots=False)
            if page.status >= 500:
                allow_all = False
                parser = Protego.parse("User-agent: *\nDisallow: /")  # server error: stay away for now (RFC 9309)
            elif page.status >= 400:
                allow_all = True  # no robots.txt: everything allowed
            else:
                parser = Protego.parse(page.text)
        except (httpx.HTTPError, BlockedURL):
            parser = Protego.parse("User-agent: *\nDisallow: /")
        self._robots[origin] = (parser, allow_all, time.monotonic())
        return parser, allow_all

    async def allowed(self, url: str) -> tuple[bool, float]:
        p = urlsplit(url)
        parser, allow_all = await self._robots_for(f"{p.scheme}://{p.netloc}")
        if allow_all or parser is None:
            return True, self.cfg.per_domain_delay
        ok = parser.can_fetch(url, self.cfg.robots_token)
        delay = parser.crawl_delay(self.cfg.robots_token) or 0
        return ok, min(max(self.cfg.per_domain_delay, float(delay)), 60.0)

    async def _raw_get(self, url: str, *, max_bytes: int, robots: bool, delay: float | None = None) -> Page:
        for _ in range(6):  # follow up to 5 redirects, re-checking each hop
            await self.guard(url)
            host = urlsplit(url).hostname or ""
            if robots:
                ok, d = await self.allowed(url)
                if not ok:
                    self.stats["robots_blocked"] += 1
                    raise BlockedURL("disallowed by robots.txt")
                delay = d
            await self._wait_turn(host, delay if delay is not None else self.cfg.per_domain_delay)
            async with self.client.stream("GET", url, headers={"Accept": "text/html,application/xhtml+xml,application/pdf,application/xml;q=0.9,*/*;q=0.5"}) as r:
                if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    continue
                body = bytearray()
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise BlockedURL("page too large")
                self.stats["fetched"] += 1
                return Page(url=str(r.url), status=r.status_code, content_type=r.headers.get("content-type", "").lower(), body=bytes(body))
        raise BlockedURL("too many redirects")

    async def get(self, url: str, *, pdf: bool = False, max_bytes: int | None = None) -> Page | None:
        """Fetch a public web page politely. Returns None if blocked, failed or not 200."""
        try:
            limit = max_bytes or (self.cfg.max_pdf_bytes if pdf else self.cfg.max_page_bytes)
            page = await self._raw_get(url, max_bytes=limit, robots=True)
        except BlockedURL:
            self.stats["blocked"] += 1
            return None
        except (httpx.HTTPError, httpx.InvalidURL, UnicodeError, ValueError):
            # A broken address on one company's site must not fail that company on every run.
            self.stats["errors"] += 1
            return None
        return page if page.status == 200 else None

    async def api(self, method: str, url: str, *, delay: float = 1.0, retries: int = 2, **kw) -> httpx.Response:
        """Call a known public API (OpenStreetMap, Wikidata, SearXNG). No robots.txt, but rate-limited.
        Busy servers (429/5xx, timeouts) are retried with growing pauses."""
        host = urlsplit(url).hostname or ""
        for attempt in range(retries + 1):
            await self._wait_turn(host, delay)
            try:
                r = await self.client.request(method, url, **kw)
                if r.status_code in (429, 502, 503, 504) and attempt < retries:
                    raise httpx.HTTPStatusError("busy", request=r.request, response=r)
                r.raise_for_status()
                return r
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                if attempt >= retries or (status is not None and status not in (429, 502, 503, 504)):
                    raise
                await asyncio.sleep(10 * (attempt + 1))
        raise RuntimeError("unreachable")
