"""Access control.

Two ways in for people:
- The KJS portal (version 0.6): its backend forwards what a logged-in portal user does, signed with the shared portal
  secret (LEADS_PORTAL_SECRET = the portal's LEAD_AGENT_SECRET) and naming the person and their role. The portal checks
  its own permissions first; here the signature proves the call came from the portal and was not changed.
- The admin bearer token (LEADS_ADMIN_TOKEN): this website's own pages, kept for admins as a fallback.
"""
import hashlib
import hmac
import re
import time
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request

from .config import settings


@dataclass
class StaffUser:
    id: str
    role: str  # "manager" or "sales"


ROLES = ("manager", "sales")
PORTAL_USER = re.compile(r"^kjs:\d{1,12}$")  # the portal's user id, e.g. "kjs:42"


def sign_as(secret: str, method: str, path: str, body: bytes, ts: int, user: str, role: str) -> str:
    """The portal's signature for a call made for one person. "portal-user" keeps it apart from the agent's and the
    Send-to-portal signatures, so none of them can be replayed as another."""
    msg = f"portal-user.{ts}.{method.upper()}.{path}.{hashlib.sha256(body).hexdigest()}.{user}.{role}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


async def _portal_user(request: Request) -> StaffUser:
    if len(settings.portal_secret) < 32:
        raise HTTPException(503, "The KJS portal link is not set up (LEADS_PORTAL_SECRET)")
    h = request.headers
    user, role = h.get("x-portal-user", ""), h.get("x-portal-role", "")
    try:
        ts = int(h.get("x-portal-timestamp", ""))
    except ValueError:
        raise HTTPException(401, "Bad signature") from None
    if not PORTAL_USER.match(user) or role not in ROLES:
        raise HTTPException(401, "Bad signature")
    if abs(time.time() - ts) > settings.signature_window_seconds:
        raise HTTPException(401, "Signature expired")
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    expected = sign_as(settings.portal_secret, request.method, path, await request.body(), ts, user, role)
    if not hmac.compare_digest(expected, h.get("x-portal-signature", "")):
        raise HTTPException(401, "Bad signature")
    return StaffUser(id=user, role=role)


async def require_staff(request: Request, authorization: str | None = Header(default=None)) -> StaffUser:
    if "x-portal-signature" in request.headers:
        return await _portal_user(request)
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
