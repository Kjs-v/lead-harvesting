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
    # Send to portal (portal.py): kjs-global-site's address on the private Docker network, e.g. http://backend:8000,
    # and the secret both sides sign with (= LEAD_AGENT_SECRET on the portal, 32+ characters). Either empty = off.
    portal_url: str = field(default_factory=lambda: os.getenv("LEADS_PORTAL_URL", ""))
    portal_secret: str = field(default_factory=lambda: os.getenv("LEADS_PORTAL_SECRET", ""))
    portal_batch: int = field(default_factory=lambda: max(1, min(200, int(os.getenv("LEADS_PORTAL_BATCH", "50")))))
    portal_max_tries: int = field(default_factory=lambda: max(1, int(os.getenv("LEADS_PORTAL_MAX_TRIES", "10"))))
    portal_timeout_seconds: float = 20
    portal_every_seconds: int = field(default_factory=lambda: max(30, int(os.getenv("LEADS_PORTAL_EVERY_SECONDS", "300"))))

    @property
    def portal_on(self) -> bool:
        return bool(self.portal_url) and len(self.portal_secret) >= 32


settings = LeadsSettings()
