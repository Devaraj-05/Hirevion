"""The one HTTP client adapters use (ADR-0064): the base URL checked against SSRF first, no
redirects, short timeouts, answers capped at 5 MiB, and failures as `AdapterError`s that name
the call, its status and what kind of trouble it is (ADR-0129), but never echo a body (which
could hold the ATS's data or secrets) or a query (which could hold an id)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import httpx

from hirevion_core.integrations.adapters.common import within
from hirevion_core.integrations.model import AdapterError, Reason
from hirevion_core.integrations.net import (
    check_reachable_publicly,
    check_shape,
    public_transport,
)

MAX_BYTES = 5 * 1024 * 1024
RATE_RETRIES = 3
RATE_WAIT_MAX = 10.0
_NEXT = re.compile(r'<([^<>]+)>\s*;[^,]*\brel="?next"?', re.IGNORECASE)


class AuthRefused(AdapterError):
    """The ATS answered 401 (`credentials`) or 403 (`permission`)."""


class _RateLimited(Exception):
    def __init__(self, wait: float) -> None:
        self.wait = wait


class _Answer(NamedTuple):
    content: bytes
    link: str


def _retry_after(value: str | None) -> float:
    try:
        return max(0.0, float(value or 1))
    except ValueError:
        return 1.0


def _reason(status: int) -> Reason:
    if status in (404, 410):
        return "not_found"
    return "down" if status >= 500 else "unexpected"


TIMEOUT = httpx.Timeout(20.0, connect=5.0)


class HttpClient:
    def __init__(
        self, base_url: str, client: httpx.AsyncClient, *, allow_private: bool, patient: bool
    ) -> None:
        self._base = base_url
        self._client = client
        self._allow_private = allow_private
        self._retries = RATE_RETRIES if patient else 0

    @classmethod
    async def open(
        cls,
        base_url: str,
        *,
        allow_private: bool,
        transport: httpx.AsyncBaseTransport | None = None,
        patient: bool = True,
    ) -> HttpClient:
        """`patient` waits and tries again when the ATS is busy; a connection test doesn't."""
        base = check_shape(base_url, allow_private=allow_private)
        if transport is None:
            await check_reachable_publicly(base, allow_private=allow_private)
        client = httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=False,
            transport=transport or (None if allow_private else public_transport()),
            trust_env=False,
        )
        return cls(base, client, allow_private=allow_private, patient=patient)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _url(self, path: str) -> str:
        bare = path.split("?")[0]
        if not bare.startswith("/") or "//" in bare or ".." in bare.split("/"):
            raise AdapterError(f"Refused path {path[:80]!r}")
        return f"{self._base}{path}"

    async def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: Any = None,
        form: dict[str, str] | None = None,
        *,
        signs_in: bool = False,
    ) -> _Answer:
        """One call; a 429 is retried after the ATS's `Retry-After` (at most 10 s, 3 times)."""
        for attempt in range(self._retries + 1):
            try:
                return await self._send_once(method, url, headers, body, form, signs_in)
            except _RateLimited as limited:
                if attempt == self._retries:
                    raise AdapterError(
                        f"{_name(method, url)}: the ATS kept answering 429"
                        if self._retries
                        else f"{_name(method, url)}: the ATS answered 429",
                        "busy",
                    ) from None
                await asyncio.sleep(min(limited.wait, RATE_WAIT_MAX))
        raise AssertionError("unreachable")

    async def _send_once(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: Any,
        form: dict[str, str] | None,
        signs_in: bool,
    ) -> _Answer:
        name = _name(method, url)
        try:
            async with self._client.stream(
                method, url, headers=headers, json=body, data=form
            ) as response:
                status = response.status_code
                if response.is_redirect:
                    raise AdapterError(
                        f"{name}: the ATS redirected; redirects aren't followed", "address"
                    )
                if status == 429:
                    raise _RateLimited(_retry_after(response.headers.get("retry-after")))
                if status == 401 or (signs_in and status in (400, 403)):
                    # A token endpoint may say an unknown client with a 400 (RFC 6749, 5.2).
                    raise AuthRefused(
                        f"{name}: the ATS refused the credentials ({status})", "credentials"
                    )
                if status == 403:
                    raise AuthRefused(f"{name}: the ATS doesn't allow this (403)", "permission")
                if status >= 400:
                    raise AdapterError(f"{name}: the ATS answered {status}", _reason(status))
                size = 0
                chunks: list[bytes] = []
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise AdapterError(f"{name}: the answer is over 5 MiB")
                    chunks.append(chunk)
                return _Answer(b"".join(chunks), response.headers.get("link", ""))
        except httpx.HTTPError as error:
            raise AdapterError(f"{name}: {type(error).__name__}", "unreachable") from error

    async def get_json(self, path: str, headers: dict[str, str]) -> Any:
        url = self._url(path)
        return _json((await self._send("GET", url, headers)).content, _name("GET", url))

    async def get_page(self, path: str, headers: dict[str, str]) -> tuple[Any, str | None]:
        """The answer, and the path of the next page its `Link` header (RFC 8288) names."""
        url = self._url(path)
        answer = await self._send("GET", url, headers)
        more = _NEXT.search(answer.link)
        return (
            _json(answer.content, _name("GET", url)),
            within(more.group(1), self._base) if more else None,
        )

    async def post_json(self, path: str, body: Any, headers: dict[str, str]) -> Any:
        """A POST whose answer is JSON (search APIs)."""
        url = self._url(path)
        answer = await self._send(
            "POST", url, {**headers, "Content-Type": "application/json"}, body
        )
        return _json(answer.content, _name("POST", url))

    async def post_form(
        self, path: str, form: dict[str, str], headers: dict[str, str], *, at: str | None = None
    ) -> Any:
        """Signs in at an OAuth token endpoint: a form POST whose answer is JSON. `at` is the
        whole address of one on a host of its own, held to the same rules as the base URL."""
        url = check_shape(at, allow_private=self._allow_private) if at else self._url(path)
        answer = await self._send("POST", url, headers, form=form, signs_in=True)
        return _json(answer.content, _name("POST", url))

    async def send_json(self, method: str, path: str, body: Any, headers: dict[str, str]) -> None:
        await self._send(
            method, self._url(path), {**headers, "Content-Type": "application/json"}, body
        )


def _name(method: str, url: str) -> str:
    """The call, without its query."""
    return f"{method} {urlsplit(url).path}"


def _json(content: bytes, name: str) -> Any:
    try:
        return json.loads(content)
    except ValueError as error:
        raise AdapterError(f"{name}: the answer isn't JSON", "address") from error
