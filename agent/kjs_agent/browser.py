"""Headless browser (Playwright + Chromium) for websites that show their contacts only through JavaScript.

Used only as a fallback, when the normal fast read of a site found no email or phone. Off unless AGENT_BROWSER=1.
The same rules as the normal fetcher apply: robots.txt, per-site delay, and the private-address guard, which is
checked on every request the page makes, redirects included.
"""
import asyncio
import logging
from urllib.parse import urlsplit

from .fetch import Fetcher, Page
from .safety.url_guard import BlockedURL

log = logging.getLogger("kjs_agent")

SKIP_TYPES = {"image", "media", "font"}  # not needed to read text; saves memory and bandwidth


# Headers the browser must not pass on (httpx sets them itself) or receive back (body is already decoded).
DROP_REQUEST = {"host", "content-length", "accept-encoding", "connection", "transfer-encoding"}
DROP_RESPONSE = {"content-encoding", "content-length", "transfer-encoding", "connection"}
MAX_CRASHES = 3  # browser restarts before the fallback turns itself off for this agent run


class TooLarge(Exception):
    pass


class Renderer:
    def __init__(self, fetcher: Fetcher, timeout_seconds: float = 20.0, max_bytes: int = 5_000_000,
                 page_budget_bytes: int = 15_000_000):
        self.fetcher = fetcher
        self.timeout_ms = int(timeout_seconds * 1000)
        self.max_bytes = max_bytes                  # one file (page, script, data...)
        self.page_budget_bytes = page_budget_bytes  # everything one page loads together
        self._pw = None
        self._browser = None
        self._start_lock = asyncio.Lock()
        self._one_at_a_time = asyncio.Semaphore(1)  # one browser page at a time: the server is small
        self._crashes = 0
        self._used = 0
        self.disabled_reason: str | None = None

    async def _ensure(self) -> bool:
        if self._browser is not None and self._browser.is_connected():
            return True
        if self.disabled_reason:
            return False
        async with self._start_lock:
            if self._browser is not None and self._browser.is_connected():
                return True
            await self._reset()  # a crashed browser is thrown away and started fresh
            try:
                from playwright.async_api import async_playwright
            except ImportError:
                self.disabled_reason = "playwright is not installed"
                log.warning("Browser fallback off: %s (pip install playwright && playwright install chromium)", self.disabled_reason)
                return False
            try:
                self._pw = await async_playwright().start()
                self._browser = await self._pw.chromium.launch(headless=True, args=[
                    "--disable-dev-shm-usage",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",  # no WebRTC side channel
                ])
            except Exception as e:  # browser binary missing, no memory...
                self.disabled_reason = f"browser failed to start: {type(e).__name__}: {e}"[:300]
                log.warning("Browser fallback off: %s", self.disabled_reason)
                await self._reset()
                return False
            log.info("Browser fallback started (Chromium)")
            return True

    async def _reset(self) -> None:
        for close in (getattr(self._browser, "close", None), getattr(self._pw, "stop", None)):
            if close:
                try:
                    await close()
                except Exception:
                    pass
        self._browser = self._pw = None

    async def close(self) -> None:
        await self._reset()

    def _crashed(self, e: Exception) -> None:
        self._crashes += 1
        log.warning("Browser crashed (%s); %s", type(e).__name__,
                    "restarting next time" if self._crashes < MAX_CRASHES else "turning the browser fallback off")
        if self._crashes >= MAX_CRASHES:
            self.disabled_reason = f"browser crashed {self._crashes} times (out of memory?)"

    async def _download(self, req) -> tuple[int, dict[str, str], bytes]:
        """Fetch one request for the browser with the agent's own client: guard, no auto-redirects, size limits."""
        headers = {k: v for k, v in (await req.all_headers()).items() if k.lower() not in DROP_REQUEST and not k.startswith(":")}
        body = bytearray()
        async with self.fetcher.client.stream(req.method, req.url, headers=headers, content=req.post_data_buffer) as r:
            declared = r.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > self.max_bytes:
                raise TooLarge(req.url)
            async for chunk in r.aiter_bytes():
                body += chunk
                self._used += len(chunk)
                if len(body) > self.max_bytes or self._used > self.page_budget_bytes:
                    raise TooLarge(req.url)
            out_headers: dict[str, str] = {}
            for k, v in r.headers.multi_items():
                k = k.lower()
                if k not in DROP_RESPONSE:  # repeated headers: Playwright expects Set-Cookie joined by newlines
                    out_headers[k] = f"{out_headers[k]}{chr(10) if k == 'set-cookie' else ', '}{v}" if k in out_headers else v
            return r.status_code, out_headers, bytes(body)

    async def _route(self, route) -> None:
        req = route.request
        if req.resource_type in SKIP_TYPES:
            await route.abort()
            return
        try:
            await self.fetcher.guard(req.url)
            if req.resource_type == "document":  # the page itself or a frame: robots.txt + polite delay
                ok, delay = await self.fetcher.allowed(req.url)
                if not ok:
                    self.fetcher.stats["robots_blocked"] += 1
                    raise BlockedURL("disallowed by robots.txt")
                await self.fetcher._wait_turn(urlsplit(req.url).hostname or "", delay)
            # Redirects go back to the browser as a 3xx, so its next hop passes through this guard again.
            status, headers, body = await self._download(req)
            await route.fulfill(status=status, headers=headers, body=body)
        except BlockedURL:
            await route.abort("blockedbyclient")
        except Exception as e:
            log.debug("Browser request refused %s: %s", req.url, type(e).__name__, exc_info=True)
            await route.abort()

    @staticmethod
    async def _no_websockets(ws) -> None:
        await ws.close()  # page scripts may not open WebSockets: they would skip the address guard

    async def render(self, url: str) -> Page | None:
        """Open a page in the browser, let its scripts run, and return the final HTML. None if blocked or failed."""
        if not await self._ensure():
            return None
        try:
            await self.fetcher.guard(url)
        except BlockedURL:
            self.fetcher.stats["blocked"] += 1
            return None
        async with self._one_at_a_time:
            ctx = None
            self._used = 0
            try:
                ctx = await self._browser.new_context(user_agent=self.fetcher.cfg.user_agent, service_workers="block",
                                                      java_script_enabled=True, accept_downloads=False)
                # On the whole context, so pop-up windows and frames are covered too.
                await ctx.route("**/*", self._route)
                await ctx.route_web_socket("**/*", self._no_websockets)
                page = await ctx.new_page()
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                if resp is None or resp.status != 200:
                    return None
                try:  # give scripts a moment to fill in contacts
                    await page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                await self.fetcher.guard(page.url)
                html = (await page.content()).encode("utf-8", "replace")
                if len(html) > self.max_bytes:
                    return None
                self.fetcher.stats["rendered"] = self.fetcher.stats.get("rendered", 0) + 1
                return Page(url=page.url, status=200, content_type="text/html; charset=utf-8", body=html)
            except BlockedURL:
                self.fetcher.stats["blocked"] += 1
                return None
            except Exception as e:
                self.fetcher.stats["errors"] += 1
                if self._browser is None or not self._browser.is_connected():
                    self._crashed(e)
                else:
                    log.info("Browser could not read %s: %s: %s", url, type(e).__name__, str(e).splitlines()[0][:200] if str(e) else "")
                return None
            finally:
                if ctx is not None:
                    try:
                        await ctx.close()
                    except Exception:
                        pass
