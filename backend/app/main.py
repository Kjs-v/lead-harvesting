"""Standalone host app, for running the leads module on its own before it is merged into the main site."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.leads import include_leads
from app.leads.db import Base, get_session_factory


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Standalone convenience only. On the main site, use migrations/leads_schema_postgres.sql or Alembic.
    Base.metadata.create_all(get_session_factory().kw["bind"])
    yield


app = FastAPI(title="KJS Lead Agent (standalone)", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])
include_leads(app)



@app.get("/health")
def health():
    return {"ok": True}
