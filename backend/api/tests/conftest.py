"""API test helpers. The database fixtures come from `backend/conftest.py`."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import cache, wraps
from typing import Any, Protocol
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.routing import _IncludedRouter
from httpx import ASGITransport, AsyncClient, Request
from redis.asyncio import Redis
from starlette.routing import BaseRoute

from hirevion_api import app as api_app
from hirevion_api import ratelimit
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7

_create_app = api_app.create_app


@cache
def _prepared() -> list[BaseRoute]:
    return [r for r in _create_app(ApiSettings()).router.routes if isinstance(r, _IncludedRouter)]


@wraps(_create_app)
def create_app(*args: Any, **kwargs: Any) -> FastAPI:
    """FastAPI prepares an app's 500 routes for its first request, which takes a second or two.
    They are the same in every app, and a request brings its own app along, so all tests share the
    ones prepared for the first."""
    app = _create_app(*args, **kwargs)
    prepared = iter(_prepared())
    app.router.routes[:] = [
        next(prepared) if isinstance(route, _IncludedRouter) else route
        for route in app.router.routes
    ]
    return app


# Before any test module takes it from there.
api_app.create_app = create_app

BASE_URL = "http://api.hirevion.localhost"
# The recruiter app's origin: session cookies are Secure, and state changes need this Origin.
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)


@pytest.fixture(autouse=True)
def generous_rate_limit_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """A loaded CI runner can take longer than production's 250 ms to answer from Valkey, which
    turns a fail-closed limit into a 503 for tests that aren't about rate limits. The
    unavailable-Valkey tests use a refused connection, so they don't depend on the budget."""
    monkeypatch.setattr(ratelimit, "BUDGET_SECONDS", 5.0)


@pytest.fixture
async def client_for() -> AsyncIterator[Callable[[FastAPI], AsyncClient]]:
    """Makes HTTP clients for an app; unhandled errors come back as responses, as in production."""
    clients: list[AsyncClient] = []

    def make(app: FastAPI) -> AsyncClient:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        client = AsyncClient(transport=transport, base_url=BASE_URL)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


@pytest.fixture
def api(app_db: Database, valkey: Redis) -> FastAPI:
    """The whole API on the test database, without background workers."""
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
    )


class Pace:
    """The interview's clock for a simulated candidate: two minutes pass per answer. Answers
    arrive at once, and an interview asks questions until its time is used (C8-4), so without it
    a simulated interview would never end."""

    def __init__(self) -> None:
        self.offset = timedelta()

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset

    def answered(self) -> None:
        self.offset += timedelta(minutes=2)


@pytest.fixture
def paced(api: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Pace:
    """Runs the API's interviews on a `Pace`, moved on by every answer the simulator sends."""
    from hirevion_interview_simulator import coding, telemetry
    from hirevion_interview_simulator.client import DesktopClient
    from hirevion_interview_simulator.interviewer import Interviewer

    pace = Pace()
    api.state.interview_clock = pace.now

    class ServerTime(datetime):
        """The desktop stamps its events in the server's time: here, the paced clock."""

        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return pace.now() if tz is not None else pace.now().replace(tzinfo=None)

    for module in (coding, telemetry):
        monkeypatch.setattr(module, "datetime", ServerTime)
    for owner, name in ((Interviewer, "hears"), (DesktopClient, "submit_code")):
        original = getattr(owner, name)

        def paced_call(*args: Any, _original: Any = original, **kwargs: Any) -> Any:
            pace.answered()
            return _original(*args, **kwargs)

        monkeypatch.setattr(owner, name, paced_call)
    return pace


@pytest.fixture
def interviewer_for(api: FastAPI, app_db: Database, valkey: Redis) -> Callable[[Any], Any]:
    """The interviewer of a seeded interview: the voice agent's engine calls, on the API's
    database, AI and (when paced) clock."""
    from hirevion_core.interview_session.conductor import Conductor
    from hirevion_interview_simulator.interviewer import Interviewer

    def make(seed: Any) -> Any:
        ai = getattr(api.state, "ai", None)

        def clock() -> datetime:
            now = getattr(api.state, "interview_clock", None)
            return now() if now is not None else datetime.now(UTC)

        conductor = Conductor(
            app_db, valkey, llm=ai.llm if ai else None, origin="agent:test", clock=clock
        )
        return Interviewer(conductor, seed.organization_id, seed.interview_id)

    return make


class SignedIn(Protocol):
    def __call__(
        self, organization_id: UUID, user_id: UUID, *, stepped_up: bool = True
    ) -> Awaitable[AsyncClient]: ...


@pytest.fixture
async def signed_in(api: FastAPI, app_db: Database) -> AsyncIterator[SignedIn]:
    """Makes a browser-like client already signed in as a user (a session made directly, so
    tests don't spend sign-in's rate limits), stepped up unless asked otherwise. It sends the
    app's Origin, the CSRF header and a fresh Idempotency-Key on every request."""
    clients: list[AsyncClient] = []

    async def make(organization_id: UUID, user_id: UUID, *, stepped_up: bool = True) -> AsyncClient:
        now = datetime.now(UTC)
        async with app_db.tenant(organization_id) as session:
            token, csrf, row = await create_session(
                session,
                user_id=user_id,
                organization_id=organization_id,
                ip=None,
                user_agent="Test browser",
                settings=IDENTITY,
                now=now,
            )
            row.stepped_up_at = now if stepped_up else now - timedelta(hours=1)

        async def fresh_key(request: Request) -> None:
            request.headers.setdefault("Idempotency-Key", f"test-{uuid7()}")

        client = AsyncClient(
            transport=ASGITransport(app=api, raise_app_exceptions=False),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
            cookies={SESSION_COOKIE: token, CSRF_COOKIE: csrf},
            event_hooks={"request": [fresh_key]},
        )
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()
