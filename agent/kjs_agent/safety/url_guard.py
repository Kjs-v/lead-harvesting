"""Stops the crawler from being pointed at internal addresses (SSRF) or forbidden sites."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from .denylist import NEVER_FETCH, host_matches


class BlockedURL(Exception):
    pass


async def check_url(url: str) -> None:
    """Raise BlockedURL unless the URL is a public http(s) address on a standard port."""
    try:
        parts = urlsplit(url)
        port = parts.port  # raises for "site.com:abc" or a port above 65535
    except ValueError as e:
        raise BlockedURL("malformed address") from e
    if parts.scheme not in ("http", "https"):
        raise BlockedURL(f"scheme {parts.scheme!r} not allowed")
    if parts.username or parts.password:
        raise BlockedURL("credentials in URL")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise BlockedURL("no host")
    if port not in (None, 80, 443):
        raise BlockedURL("non-standard port")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise BlockedURL("internal host")
    if host_matches(host, NEVER_FETCH):
        raise BlockedURL("site does not allow automated access")
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise BlockedURL(f"DNS lookup failed: {e.strerror or e}") from None
        ips = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    for ip in ips:
        if not ip.is_global or ip.is_multicast:
            raise BlockedURL("resolves to a private or reserved address")
