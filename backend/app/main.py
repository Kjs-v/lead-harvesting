"""Standalone host app, for running the leads module on its own before it is merged into the main site."""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.leads import include_leads
from app.leads import portal
from app.leads.config import settings
from app.leads.db import Base, fill_search_text, get_session_factory, upgrade_indexes, upgrade_schema

log = logging.getLogger("leads.portal")


def _deliver_once() -> None:
    with get_session_factory()() as db:
        counts = portal.deliver_due(db)
    if any(counts.get(k) for k in ("sent", "duplicate", "refused", "waiting", "failed")):
        log.info("portal delivery: %s", counts)


async def _portal_loop() -> None:
    """Leads that could not reach the portal (it was down) are tried again here, every LEADS_PORTAL_EVERY_SECONDS."""
    while True:
        await asyncio.sleep(settings.portal_every_seconds)
        try:
            await asyncio.to_thread(_deliver_once)
        except Exception:  # never stop the loop: the next round tries again
            log.exception("portal delivery failed")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Standalone convenience only. On the main site, use migrations/leads_schema_postgres.sql or Alembic.
    engine = get_session_factory().kw["bind"]
    Base.metadata.create_all(engine)
    upgrade_schema(engine)  # columns added in later versions (e.g. run report details in 0.2.1)
    upgrade_indexes(engine)  # 0.3: index for the alert check on a table that already existed
    fill_search_text(engine)  # 0.3: search without accents / Turkish i for leads saved earlier
    loop = asyncio.create_task(_portal_loop()) if settings.portal_on else None  # 0.5: Send to portal retries
    yield
    if loop:
        loop.cancel()
        with suppress(asyncio.CancelledError):
            await loop


app = FastAPI(title="KJS Lead Agent (standalone)", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])
include_leads(app)



@app.get("/health")
def health():
    return {"ok": True}
