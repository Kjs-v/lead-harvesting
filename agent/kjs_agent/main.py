"""KJS Lead Agent.

  python -m kjs_agent serve                         # run 24/7: fetch due tasks from the website, find leads, send them
  python -m kjs_agent try task.json [--out x.json]  # test a task locally without the website (prints leads)
"""
import argparse
import asyncio
import json
import logging
import sys
import time
from dataclasses import asdict

from .browser import Renderer
from .client import WebsiteClient
from .config import VERSION, AgentConfig
from .fetch import Fetcher
from .pipeline.ai import AI
from .pipeline.run import run_task
from .pipeline.verify import Verifier
from .store import Store

log = logging.getLogger("kjs_agent")


class Context:
    def __init__(self, cfg: AgentConfig, store: Store | None = None):
        self.cfg = cfg
        self.fetcher = Fetcher(cfg)
        self.verifier = Verifier()
        self.ai = AI(cfg.ollama_url, cfg.ollama_model)
        self.store = store or Store(cfg.store_path)
        self.renderer = Renderer(self.fetcher, cfg.timeout_seconds, cfg.max_page_bytes) if cfg.browser else None

    def log(self, msg: str) -> None:
        log.info(msg)

    async def close(self) -> None:
        if self.renderer:
            await self.renderer.close()
        await self.fetcher.close()
        await self.ai.client.aclose()


async def flush_outbox(ctx: Context, site: WebsiteClient) -> tuple[dict[str, str], bool]:
    """Send everything waiting in the outbox. Returns (results per lead, whether the website could be reached)."""
    results: dict[str, str] = {}
    while batch := ctx.store.outbox_take(50):
        ids = [i for i, _ in batch]
        try:
            res = await site.send_leads([p for _, p in batch])
        except Exception as e:
            ctx.store.outbox_failed(ids)
            log.warning("Could not send leads to the website (%s); will retry", type(e).__name__)
            return results, False
        ctx.store.outbox_done(ids)
        results.update(res)
    return results, True


class LiveSender:
    """Sends each lead to the website as soon as it is ready. Leads are saved in the outbox first, so nothing is lost
    if the website is down; after a failure it waits a minute before trying again (the end-of-run send still runs)."""
    RETRY_AFTER = 60.0

    def __init__(self, ctx: Context, site: WebsiteClient):
        self.ctx, self.site = ctx, site
        self.outcomes: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._pause_until = 0.0

    async def add(self, lead: dict) -> None:
        self.ctx.store.outbox_add([lead])
        if self._lock.locked():
            return  # a send is already running and keeps going until the outbox is empty; no need to queue behind it
        await self.flush()

    async def flush(self, force: bool = False) -> None:
        if not force and time.monotonic() < self._pause_until:
            return
        async with self._lock:  # one send at a time, so a lead is never sent twice
            res, ok = await flush_outbox(self.ctx, self.site)
            self.outcomes.update(res)
            if not ok:
                self._pause_until = time.monotonic() + self.RETRY_AFTER


async def serve(cfg: AgentConfig) -> None:
    ctx = Context(cfg)
    site = WebsiteClient(cfg.website_url, cfg.agent_secret)
    log.info("Agent %s started. Website: %s. Web search: %s. AI: %s. Browser: %s", VERSION, cfg.website_url,
             "on" if cfg.searxng_url else "off", "on" if cfg.ollama_url else "off (rules only)", "on" if cfg.browser else "off")
    while True:
        try:
            await site.heartbeat(VERSION, {"outbox": ctx.store.outbox_size(), "fetch": ctx.fetcher.stats,
                                           "web_search": bool(cfg.searxng_url), "ai": bool(cfg.ollama_url),
                                           "browser": bool(ctx.renderer and not ctx.renderer.disabled_reason)})
            await flush_outbox(ctx, site)
            claimed = await site.claim_tasks()
            for task in claimed["tasks"]:
                log.info("Running task %s: %s", task["id"], task["name"])
                sender = LiveSender(ctx, site)
                res = await run_task(task, ctx, set(claimed["blocked_domains"]), set(claimed["blocked_names"]),
                                     on_lead=sender.add)
                await sender.flush(force=True)  # anything that could not be sent during the run
                outcome = sender.outcomes
                for rep in res.reports:
                    rep.new_leads = sum(1 for l in res.leads if l["source"] == rep.source and outcome.get(l["external_key"]) == "added")
                    await site.report_run(asdict(rep))
                log.info("Task %s done: %d leads sent", task["id"], len(res.leads))
        except Exception as e:
            log.exception("Agent loop error: %s", e)
        await asyncio.sleep(cfg.poll_seconds)


async def try_task(cfg: AgentConfig, path: str, out: str | None) -> None:
    with open(path, encoding="utf-8") as f:
        task = json.load(f)
    task.setdefault("id", 0)
    ctx = Context(cfg, Store(":memory:"))
    try:
        res = await run_task(task, ctx)
    finally:
        await ctx.close()
    for rep in res.reports:
        print(f"[{rep.source}] {rep.status}: found {rep.found}" + (f" ERROR {rep.error}" if rep.error else ""), file=sys.stderr)
    print(f"{len(res.leads)} leads. Fetch stats: {ctx.fetcher.stats}", file=sys.stderr)
    text = json.dumps(res.leads, ensure_ascii=False, indent=2)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="kjs_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    t = sub.add_parser("try")
    t.add_argument("task_file")
    t.add_argument("--out")
    a = p.parse_args()
    cfg = AgentConfig()
    asyncio.run(serve(cfg) if a.cmd == "serve" else try_task(cfg, a.task_file, a.out))


if __name__ == "__main__":
    main()
