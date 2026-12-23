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
from collections import Counter
from dataclasses import asdict

import httpx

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
        self.ai = AI(cfg.ollama_url, cfg.ollama_model, providers=cfg.ai_providers())
        self.store = store or Store(cfg.store_path)
        self.renderer = Renderer(self.fetcher, cfg.timeout_seconds, cfg.max_page_bytes) if cfg.browser else None

    def log(self, msg: str) -> None:
        log.info(msg)

    async def close(self) -> None:
        if self.renderer:
            await self.renderer.close()
        await self.fetcher.close()
        await self.ai.client.aclose()


# The website answered "this request is wrong": sending the same lead again will fail the same way.
REFUSED = {400, 413, 422}
SERVER_FAIL_LIMIT = 20  # a lead that makes the website fail this often, while other leads go through, is set aside


def _refused(e: Exception) -> bool:
    return isinstance(e, httpx.HTTPStatusError) and e.response.status_code in REFUSED


def _server_failed(e: Exception) -> bool:
    """The website answered but failed (5xx, or a reply that is not JSON, such as a proxy error page). It may be
    down, or one lead in the batch may be breaking it: sending one by one tells which."""
    return (isinstance(e, httpx.HTTPStatusError) and e.response.status_code >= 500) or isinstance(e, ValueError)


async def flush_outbox(ctx: Context, site: WebsiteClient) -> tuple[dict[str, str], bool]:
    """Send everything waiting in the outbox. Returns (results per lead, whether the website could be reached).
    Website down or busy: every lead stays in the outbox, however long it takes. Website refuses a batch: the leads
    are sent one by one, so one bad lead can't hold back the others, and only the refused one is set aside.
    Website fails (5xx) on a batch: also one by one. A lead that fails while others go through is counted, and set
    aside after SERVER_FAIL_LIMIT such rounds; if none goes through, the website is down and nothing is counted."""
    results: dict[str, str] = {}
    after = 0  # leads that failed in this round stay for the next round; read on past them
    while batch := ctx.store.outbox_take(50, after):
        after = batch[-1][0]
        try:
            results.update(await site.send_leads([p for _, p in batch]))
            ctx.store.outbox_done([i for i, _ in batch])
            continue
        except Exception as e:
            if not (_refused(e) or _server_failed(e)):
                log.warning("Could not send leads to the website (%s); will retry", type(e).__name__)
                return results, False
        failed: list[tuple[int, dict]] = []
        went_through = 0
        for i, payload in batch:
            try:
                results.update(await site.send_leads([payload]))
                ctx.store.outbox_done([i])
                went_through += 1
            except Exception as e:
                if _refused(e):
                    ctx.store.outbox_set_aside([i])
                    results[payload.get("external_key", "")] = f"error: refused ({e.response.status_code})"
                    log.warning("The website refused lead %s (%s); set aside", payload.get("name"), e.response.status_code)
                elif _server_failed(e):
                    failed.append((i, payload))
                else:
                    log.warning("Could not send leads to the website (%s); will retry", type(e).__name__)
                    return results, False
        if failed and not went_through:
            log.warning("The website is failing (server error); will retry")
            return results, False
        for i in ctx.store.outbox_failed([i for i, _ in failed], SERVER_FAIL_LIMIT):
            payload = dict(failed)[i]
            results[payload.get("external_key", "")] = "error: website kept failing on this lead"
            log.warning("The website kept failing on lead %s; set aside", payload.get("name"))
    return results, True


def sent_summary(leads: list[dict], source: str, outcome: dict[str, str]) -> tuple[int, dict[str, int]]:
    """For one source: how many leads are new (in the lists or the Review queue), and what happened to each."""
    counts: Counter = Counter()
    for lead in leads:
        if lead["source"] == source:
            res = outcome.get(lead["external_key"], "waiting")  # waiting = still in the outbox, sent later
            counts["error" if res.startswith("error") else res] += 1
    return counts["added"] + counts["review"], dict(counts)


def fit_details(details: dict, limit: int = 6000) -> dict:
    """Keep a run report's details well under the website's size limit: shorter notes, then fewer."""
    d = dict(details)
    if d.get("notes"):
        d["notes"] = [str(n)[:400] for n in d["notes"][:8]]
    while len(json.dumps(d, default=str)) > limit and d.get("notes"):
        d["notes"] = d["notes"][:-1]
    if len(json.dumps(d, default=str)) > limit:
        d = {k: v for k, v in d.items() if k in ("dropped", "sent")}
    return d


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
             "on" if cfg.searxng_url else "off", " > ".join(ctx.ai.names) or "off (rules only)", "on" if cfg.browser else "off")
    while True:
        try:
            await site.heartbeat(VERSION, {"outbox": ctx.store.outbox_size(), "outbox_refused": ctx.store.outbox_refused(), "fetch": ctx.fetcher.stats,
                                           "web_search": bool(cfg.searxng_url), "ai": ctx.ai.available, "ai_models": ctx.ai.names,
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
                    rep.new_leads, sent = sent_summary(res.leads, rep.source, outcome)
                    if sent:
                        rep.details["sent"] = sent
                    rep.details = fit_details(rep.details)
                    try:
                        await site.report_run(asdict(rep))
                    except Exception as e:  # a lost report must not stop the other reports and tasks
                        log.warning("Could not save the run report for task %s / %s: %s", task["id"], rep.source, e)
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
        for note in rep.details.get("notes", []):
            print(f"    note: {note}", file=sys.stderr)
        if rep.details.get("dropped"):
            print(f"    dropped: {rep.details['dropped']}", file=sys.stderr)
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
