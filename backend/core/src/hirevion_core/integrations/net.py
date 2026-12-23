"""Where an integration may send requests (ADR-0064): an organisation types the base URL, so
the server must not become a way into its own network (SSRF).

- HTTPS only (HTTP only with `allow_private`, for local mocks).
- No credentials or fragments in the URL.
- Every address the host resolves to must be public: loopback, private, link-local (cloud
  metadata), multicast and reserved ranges are refused, unless `allow_private`.
- Adapters follow no redirects, so a public host can't bounce a request inside.
- Each connection is made to an address checked at connect time (`PublicOnlyBackend`), so a
  name that changes its answer after the first check (DNS rebinding) still can't reach inside.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

from hirevion_core.integrations.model import AdapterError


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def public_addresses(host: str, port: int | None = None) -> list[str]:
    """The host's addresses, if every one of them is public; `AdapterError` otherwise."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise AdapterError(f"The ATS host {host} can't be found", "address") from error
    addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))
    if not addresses or not all(_public(a) for a in addresses):
        raise AdapterError(f"The ATS host {host} isn't a public address", "address")
    return addresses


def check_shape(url: str, *, allow_private: bool, query: bool = False) -> str:
    """The URL without a trailing slash, if its form is acceptable; `AdapterError` otherwise.
    With `query` it may carry a query, and stays exactly as it was typed."""
    # urlsplit drops tabs and newlines silently: refuse them, and any other space or control.
    if any(c.isspace() or ord(c) < 32 or c == "\x7f" for c in url):
        raise AdapterError("The base URL can't hold spaces or control characters", "address")
    try:
        parts = urlsplit(url)
        port = parts.port  # a port that isn't a number in range raises
    except ValueError as error:
        raise AdapterError("The base URL isn't a valid address", "address") from error
    if port == 0:
        raise AdapterError("The base URL isn't a valid address", "address")
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise AdapterError("The base URL must be an https:// address", "address")
    if parts.scheme == "http" and not allow_private:
        raise AdapterError("The base URL must use https://", "address")
    if parts.username or parts.password or parts.fragment or (parts.query and not query):
        raise AdapterError("The base URL can't hold credentials, a query or a fragment", "address")
    return url if query else url.rstrip("/")


async def check_reachable_publicly(url: str, *, allow_private: bool) -> None:
    """Refuses a host that resolves to any non-public address."""
    if allow_private:
        return
    await public_addresses(urlsplit(url).hostname or "")


class PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Resolves each host itself, refuses it unless every address is public, and connects to the
    checked address (TLS still verifies the host name)."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            addresses = await public_addresses(host, port)
        except AdapterError as error:
            raise httpcore.ConnectError(str(error)) from error
        return await self._inner.connect_tcp(
            addresses[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Any = None
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix sockets aren't allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def public_transport() -> httpx.AsyncHTTPTransport:
    """httpx's transport, its connection pool using `PublicOnlyBackend`. httpx takes no backend
    argument, so the pool is replaced after construction (checked by a test)."""
    transport = httpx.AsyncHTTPTransport(http2=False, retries=0)
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        http1=True,
        http2=False,
        network_backend=PublicOnlyBackend(),
    )
    return transport
