"""Standalone host app, for running the leads module on its own before it is merged into the main site."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.leads import include_leads
from app.leads.db import Base, fill_search_text, get_session_factory, upgrade_indexes, upgrade_schema


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Standalone convenience only. On the main site, use migrations/leads_schema_postgres.sql or Alembic.
    engine = get_session_factory().kw["bind"]
    Base.metadata.create_all(engine)
    upgrade_schema(engine)  # columns added in later versions (e.g. run report details in 0.2.1)
    upgrade_indexes(engine)  # 0.3: index for the alert check on a table that already existed
    fill_search_text(engine)  # 0.3: search without accents / Turkish i for leads saved earlier
    yield


app = FastAPI(title="KJS Lead Agent (standalone)", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])
include_leads(app)



@app.get("/health")
def health():
    return {"ok": True}
