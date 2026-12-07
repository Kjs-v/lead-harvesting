"""Settings for the leads module. Values come from environment variables.

When merged into the main website, these can move into the site's own settings object.
"""
import os
from dataclasses import dataclass, field
from datetime import date


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


@dataclass(frozen=True)
class LeadsSettings:
    database_url: str = field(default_factory=lambda: os.getenv("LEADS_DATABASE_URL", "sqlite:///./leads_dev.db"))
    # Shared secret for the agent's signed requests. Must be long and random in production.
    agent_secret: str = field(default_factory=lambda: os.getenv("LEADS_AGENT_SECRET", ""))
    # Optional: only these client IPs may call /internal/agent/* (the agent VPS). Empty = any.
    agent_allowed_ips: list[str] = field(default_factory=lambda: _list("LEADS_AGENT_ALLOWED_IPS"))
    # Standalone mode only: bearer token for the dashboard. Replaced by the site's login on merge.
    admin_token: str = field(default_factory=lambda: os.getenv("LEADS_ADMIN_TOKEN", ""))
    unit2_launch: date = field(default_factory=lambda: date.fromisoformat(os.getenv("LEADS_UNIT2_LAUNCH", "2027-03-01")))
    signature_window_seconds: int = 300


settings = LeadsSettings()
