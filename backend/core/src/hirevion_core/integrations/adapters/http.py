"""The one HTTP client adapters use (ADR-0064): the base URL checked against SSRF first, no
redirects, short timeouts, answers capped at 5 MiB, and failures as `AdapterError`s that name
the call and its status but never echo a body (which could hold the ATS's data or secrets)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.net import (
    check_reachable_publicly,
    check_shape,
    public_transport,
)

MAX_BYTES = 5 * 1024 * 1024
RATE_RETRIES = 3
RATE_WAIT_MAX = 10.0


class AuthRefused(AdapterError):
    """The ATS answered 401 or 403."""


class _RateLimited(Exception):
    def __init__(self, wait: float) -> None:
        self.wait = wait


def _retry_after(value: str | None) -> float:
    try:
        return max(0.0, float(value or 1))
    except ValueError:
        return 1.0


TIMEOUT = httpx.Timeout(20.0, connect=5.0)


class HttpClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base = base_url
        self._client = client

    @classmethod
    async def open(
        cls,
        base_url: str,
        *,
        allow_private: bool,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> HttpClient:
        base = check_shape(base_url, allow_private=allow_private)
        if transport is None:
            await check_reachable_publicly(base, allow_private=allow_private)
        client = httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=False,
            transport=transport or (None if allow_private else public_transport()),
            trust_env=False,
        )
        return cls(base, client)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _url(self, path: str) -> str:
        if not path.startswith("/") or "//" in path or ".." in path.split("?")[0].split("/"):
            raise AdapterError(f"Refused path {path[:80]!r}")
        return f"{self._base}{path}"

    async def _send(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: Any = None,
        form: dict[str, str] | None = None,
    ) -> bytes:
        """One call; a 429 is retried after the ATS's `Retry-After` (at most 10 s, 3 times)."""
        for attempt in range(RATE_RETRIES + 1):
            try:
                return await self._send_once(method, path, headers, body, form)
            except _RateLimited as limited:
                if attempt == RATE_RETRIES:
                    raise AdapterError(f"{method} {path}: the ATS kept answering 429") from None
                await asyncio.sleep(min(limited.wait, RATE_WAIT_MAX))
        raise AssertionError("unreachable")

    async def _send_once(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: Any = None,
        form: dict[str, str] | None = None,
    ) -> bytes:
        try:
            async with self._client.stream(
                method, self._url(path), headers=headers, json=body, data=form
            ) as response:
                if response.is_redirect:
                    raise AdapterError(
                        f"{method} {path}: the ATS redirected; redirects aren't followed"
                    )
                if response.status_code == 429:
                    raise _RateLimited(_retry_after(response.headers.get("retry-after")))
                if response.status_code in (401, 403):
                    raise AuthRefused(
                        f"{method} {path}: the ATS refused the credentials ({response.status_code})"
                    )
                if response.status_code >= 400:
                    raise AdapterError(f"{method} {path}: the ATS answered {response.status_code}")
                size = 0
                chunks: list[bytes] = []
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise AdapterError(f"{method} {path}: the answer is over 5 MiB")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as error:
            raise AdapterError(f"{method} {path}: {type(error).__name__}") from error

    async def get_json(self, path: str, headers: dict[str, str]) -> Any:
        content = await self._send("GET", path, headers)
        try:
            return json.loads(content)
        except ValueError as error:
            raise AdapterError(f"GET {path}: the answer isn't JSON") from error

    async def post_json(self, path: str, body: Any, headers: dict[str, str]) -> Any:
        """A POST whose answer is JSON (search APIs)."""
        content = await self._send(
            "POST", path, {**headers, "Content-Type": "application/json"}, body
        )
        try:
            return json.loads(content)
        except ValueError as error:
            raise AdapterError(f"POST {path}: the answer isn't JSON") from error

    async def post_form(self, path: str, form: dict[str, str], headers: dict[str, str]) -> Any:
        """A form POST whose answer is JSON (OAuth token endpoints)."""
        content = await self._send("POST", path, headers, form=form)
        try:
            return json.loads(content)
        except ValueError as error:
            raise AdapterError(f"POST {path}: the answer isn't JSON") from error

    async def send_json(self, method: str, path: str, body: Any, headers: dict[str, str]) -> None:
        await self._send(method, path, {**headers, "Content-Type": "application/json"}, body)
