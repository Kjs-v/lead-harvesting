"""Access control.

`require_staff` / `require_manager` are the ONLY places to change when merging into the main site:
replace their bodies with the site's existing login dependency (e.g. `Depends(get_current_user)`)
and map the site's roles. In standalone mode a single admin bearer token is used.
"""
import hashlib
import hmac
import time
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request

from .config import settings


@dataclass
class StaffUser:
    id: str
    role: str  # "manager" or "sales"


def require_staff(authorization: str | None = Header(default=None)) -> StaffUser:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not settings.admin_token or not token or not hmac.compare_digest(token, settings.admin_token):
        raise HTTPException(401, "Not signed in")
    return StaffUser(id="admin", role="manager")


def require_manager(user: StaffUser = Depends(require_staff)) -> StaffUser:
    if user.role != "manager":
        raise HTTPException(403, "Managers only")
    return user


def sign(secret: str, method: str, path: str, body: bytes, ts: int) -> str:
    msg = f"{ts}.{method.upper()}.{path}.{hashlib.sha256(body).hexdigest()}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


async def require_agent(request: Request) -> None:
    """Agent requests must be signed: X-Agent-Timestamp + X-Agent-Signature (HMAC-SHA256)."""
    if not settings.agent_secret or len(settings.agent_secret) < 32:
        raise HTTPException(503, "Agent secret not configured")
    if settings.agent_allowed_ips and (request.client is None or request.client.host not in settings.agent_allowed_ips):
        raise HTTPException(403, "Forbidden")
    try:
        ts = int(request.headers.get("x-agent-timestamp", ""))
    except ValueError:
        raise HTTPException(401, "Bad signature") from None
    if abs(time.time() - ts) > settings.signature_window_seconds:
        raise HTTPException(401, "Signature expired")
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    expected = sign(settings.agent_secret, request.method, path, await request.body(), ts)
    if not hmac.compare_digest(expected, request.headers.get("x-agent-signature", "")):
        raise HTTPException(401, "Bad signature")
