"""Signed calls from the agent to the website's private API (/internal/agent/*)."""
import hashlib
import hmac
import json
import time

import httpx


def sign(secret: str, method: str, path: str, body: bytes, ts: int) -> str:
    msg = f"{ts}.{method.upper()}.{path}.{hashlib.sha256(body).hexdigest()}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


class WebsiteClient:
    def __init__(self, base_url: str, secret: str, client: httpx.AsyncClient | None = None):
        if len(secret) < 32:
            raise ValueError("AGENT_SECRET must be at least 32 characters")
        self.base_url = base_url
        self.secret = secret
        self.client = client or httpx.AsyncClient(timeout=60)

    async def _call(self, method: str, path: str, body=None) -> dict:
        raw = json.dumps(body, default=str).encode() if body is not None else b""
        ts = int(time.time())
        r = await self.client.request(method, self.base_url + path, content=raw, headers={
            "Content-Type": "application/json", "X-Agent-Timestamp": str(ts), "X-Agent-Signature": sign(self.secret, method, path, raw, ts)})
        r.raise_for_status()
        return r.json()

    async def claim_tasks(self) -> dict:
        return await self._call("POST", "/internal/agent/claim-tasks")

    async def send_leads(self, leads: list[dict]) -> dict[str, str]:
        """external_key -> added | review | merged | seen | suppressed | blocked | skipped | error: ...
        ("review" = added, but put in the Review queue)."""
        body = await self._call("POST", "/internal/agent/leads", {"leads": leads})
        results = dict(body["results"])
        for key in body.get("review") or []:
            if results.get(key) == "added":
                results[key] = "review"
        return results

    async def report_run(self, report: dict) -> None:
        await self._call("POST", "/internal/agent/runs", report)

    async def heartbeat(self, version: str, info: dict) -> None:
        await self._call("POST", "/internal/agent/heartbeat", {"version": version, "info": info})
