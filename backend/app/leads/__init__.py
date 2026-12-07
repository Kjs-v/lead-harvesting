"""KJS Lead Agent: website-side module.

Merge into the main FastAPI app with:

    from app.leads import include_leads
    include_leads(app)

See backend/INTEGRATION.md.
"""
from fastapi import FastAPI

from .router_dashboard import router as dashboard_router
from .router_internal import router as internal_router


def include_leads(app: FastAPI) -> None:
    app.include_router(dashboard_router)
    app.include_router(internal_router)
