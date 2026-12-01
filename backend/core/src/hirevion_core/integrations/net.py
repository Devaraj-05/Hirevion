"""Where an integration may send requests (ADR-0064): an organisation types the base URL, so
the server must not become a way into its own network (SSRF).

- HTTPS only (HTTP only with `allow_private`, for local mocks).
- No credentials or fragments in the URL.
- Every address the host resolves to must be public: loopback, private, link-local (cloud
  metadata), multicast and reserved ranges are refused, unless `allow_private`.
- Adapters send no redirects on, so a public host can't bounce a request inside.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from hirevion_core.integrations.model import AdapterError


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def check_shape(url: str, *, allow_private: bool) -> str:
    """The URL without a trailing slash, if its form is acceptable; `AdapterError` otherwise."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise AdapterError("The base URL must be an https:// address")
    if parts.scheme == "http" and not allow_private:
        raise AdapterError("The base URL must use https://")
    if parts.username or parts.password or parts.fragment or parts.query:
        raise AdapterError("The base URL can't hold credentials, a query or a fragment")
    return url.rstrip("/")


async def check_reachable_publicly(url: str, *, allow_private: bool) -> None:
    """Refuses a host that resolves to any non-public address."""
    if allow_private:
        return
    host = urlsplit(url).hostname or ""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as error:
        raise AdapterError(f"The ATS host {host} can't be found") from error
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_public(str(a)) for a in addresses):
        raise AdapterError(f"The ATS host {host} isn't a public address")
