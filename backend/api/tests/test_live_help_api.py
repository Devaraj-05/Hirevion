"""Live help over HTTP (ADR-0116): the candidate asks from the desktop, a recruiter answers from
the web app, and the interview waits meanwhile."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.engine import phrasing
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.conductor import Conductor
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import AuditLog, HelpRequest
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
AGENT = By("agent", "test")


@pytest.fixture
def api(app_db: Database, valkey: Redis) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),
        media=FakeMedia(),
    )


@dataclass
class Web:
    """A signed-in person in the web app."""

    http: AsyncClient
    token: str
    csrf: str

    async def call(self, method: str, path: str, body: Any = None) -> Response:
        return await self.http.request(
            method,
            f"/api/v1{path}",
            json=body,
            headers={
                "Origin": ORIGIN,
                "X-CSRF-Token": self.csrf,
                "Cookie": f"{SESSION_COOKIE}={self.token}; {CSRF_COOKIE}={self.csrf}",
            },
        )

    async def ok(self, method: str, path: str, body: Any = None) -> Any:
        answer = await self.call(method, path, body)
        assert answer.status_code < 400, answer.text
        return answer.json()


@dataclass
class Help:
    org: UUID
    interview: str
    desktop: DesktopClient
    recruiter: Web
    sign_in: Callable[[UUID, UUID], Awaitable[Web]]
    db: Database
    valkey: Redis

    async def start(self) -> Conductor:
        briefing = await self.desktop.briefing(self.interview)
        check = await self.desktop.system_check(self.interview, briefing["mandatory_checks"])
        consent = await self.desktop.consent(self.interview, briefing["notice"])
        await self.desktop.start(self.interview, check["id"], consent["id"])
        agent = Conductor(self.db, self.valkey, llm=None, media=FakeMedia(), origin="voice")
        await agent.begin(self.org, UUID(self.interview), by=AGENT)
        return agent


@pytest.fixture
async def live(
    api: FastAPI,
    client_for: Callable[[FastAPI], AsyncClient],
    app_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_user: Any,
) -> Help:
    async def sign_in(org: UUID, user: UUID) -> Web:
        async with app_db.tenant(org) as session:
            token, csrf, _ = await create_session(
                session,
                user_id=user,
                organization_id=org,
                ip=None,
                user_agent=None,
                settings=IDENTITY,
                now=datetime.now(UTC),
            )
        return Web(client_for(api), token, csrf)

    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine, app_db, org, recruiter, password=PASSWORD, settings=IDENTITY
    )
    desktop = DesktopClient(client_for(api), base_url=BASE)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    return Help(
        org, str(seed.interview_id), desktop, await sign_in(org, recruiter), sign_in, app_db, valkey
    )


async def test_help_before_the_interview(live: Help) -> None:
    assert (await live.desktop.help(live.interview))["help"] is None
    asked = await live.desktop.ask_for_help(live.interview, "camera", "My picture is black")
    assert asked["help"]["status"] == "waiting" and not asked["help"]["overdue"]
    assert asked["help"]["waiting_until"] is None and asked["company"]

    (row,) = (await live.recruiter.ok("GET", "/help-requests/waiting"))["items"]
    assert (row["reason"], row["seen"], row["interview_id"]) == ("camera", False, live.interview)
    assert row["candidate_name"] and row["job_title"]
    path = f"/help-requests/{row['id']}"
    seen = await live.recruiter.ok("POST", f"{path}/seen")
    assert (seen["status"], seen["asked_when"]) == ("seen", "before")
    assert (await live.desktop.help(live.interview))["help"]["status"] == "seen"

    await live.recruiter.ok("POST", f"{path}/messages", {"text": "Open the camera's cover"})
    assert not (await live.recruiter.ok("GET", "/help-requests/waiting"))["items"]
    told = (await live.desktop.help(live.interview))["help"]
    assert told["status"] == "answered"
    assert [(m["sender"], m["text"]) for m in told["messages"]] == [
        ("candidate", "My picture is black"),
        ("team", "Open the camera's cover"),
    ]
    assert told["messages"][1]["author"]
    # Nothing waits, so there is no time to add.
    refused = await live.recruiter.call("POST", f"{path}/more-time")
    assert (refused.status_code, refused.json()["code"]) == (409, "help-no-more-time")

    await live.desktop.help(live.interview, "messages", "It works, thank you")
    done = await live.recruiter.ok("POST", f"{path}/close")
    assert (done["status"], done["closed_by"]) == ("closed", "team")
    assert (await live.desktop.help(live.interview))["help"]["status"] == "closed"
    (kept,) = await live.recruiter.ok("GET", f"/interviews/{live.interview}/help-requests")
    assert len(kept["messages"]) == 3
    async with live.db.tenant(live.org) as session:
        actions = set(await session.scalars(select(AuditLog.action)))
    assert {
        "interview.help.requested",
        "interview.help_seen",
        "interview.help_replied",
        "interview.help.closed",
    } <= actions


async def test_a_running_interview_waits_until_the_candidate_carries_on(live: Help) -> None:
    agent = await live.start()
    interview = UUID(live.interview)
    asked = await live.desktop.ask_for_help(live.interview, "sound")
    until = datetime.fromisoformat(asked["waiting_until"])
    assert timedelta(minutes=9) < until - datetime.now(UTC) <= timedelta(minutes=10)
    said = await agent.tick(live.org, interview, by=AGENT)
    assert said is not None and said.say == phrasing.of("en").waiting_for_help

    (row,) = (await live.recruiter.ok("GET", "/help-requests/waiting"))["items"]
    assert row["waiting_until"] == asked["waiting_until"]
    more = await live.recruiter.ok("POST", f"/help-requests/{row['id']}/more-time")
    assert datetime.fromisoformat(more["waiting_until"]) == until + timedelta(minutes=5)
    assert (more["asked_when"], more["interview_status"]) == ("during", "in_progress")

    on = await live.desktop.help(live.interview, "continue")
    assert on["waiting_until"] is None and on["help"]["status"] == "waiting"
    back = await agent.tick(live.org, interview, by=AGENT)
    assert back is not None and back.say.startswith(phrasing.of("en").help_carry_on)
    async with live.db.tenant(live.org) as session:
        assert (await session.scalars(select(HelpRequest.paused))).all() == [True]

    # Asking again while the first is open waits again, and tells nobody twice.
    again = await live.desktop.ask_for_help(live.interview, "sound", "It is gone again")
    assert again["help"]["id"] == asked["help"]["id"] and again["waiting_until"]
    closed = await live.desktop.help(live.interview, "close")
    assert closed["waiting_until"] is None and closed["help"]["status"] == "closed"


async def test_nobody_else_may_look(
    live: Help, admin_engine: AsyncEngine, make_organization: Any, make_user: Any
) -> None:
    asked = await live.desktop.ask_for_help(live.interview, "other", "Private words")
    path = f"/help-requests/{asked['help']['id']}"
    other = await make_user(live.org, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        # As every new recruiter: only their own jobs (C8-23).
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": other}
        )
    colleague = await live.sign_in(live.org, other)
    globex = await make_organization("Globex")
    stranger = await live.sign_in(globex, await make_user(globex, roles=["org_admin"]))
    for person in (colleague, stranger):
        assert not (await person.ok("GET", "/help-requests/waiting"))["items"]
        for method, step in (
            ("GET", ""),
            ("POST", "/seen"),
            ("POST", "/close"),
            ("POST", "/more-time"),
        ):
            answer = await person.call(method, f"{path}{step}")
            assert answer.status_code == 404, (method, step)
        answer = await person.call("POST", f"{path}/messages", {"text": "Hello"})
        assert answer.status_code == 404
    reviewer = await live.sign_in(live.org, await make_user(live.org, roles=["interviewer"]))
    assert (await reviewer.call("GET", "/help-requests/waiting")).status_code == 403
    assert (await reviewer.call("GET", path)).status_code == 403


async def test_what_cannot_be_asked(live: Help) -> None:
    with pytest.raises(SimulatorError) as refused:
        await live.desktop.help(live.interview, "messages", "Hello?")
    assert refused.value.response.json()["code"] == "help-closed"
    with pytest.raises(SimulatorError) as refused:
        await live.desktop.ask_for_help(live.interview, "marks")
    assert refused.value.response.status_code == 422
    # One interview's token is no use for another.
    path = f"/interviews/{uuid4()}/help"
    answer = await live.desktop.session_call("POST", live.interview, path, {"reason": "sound"})
    assert answer.status_code in (401, 403)
    for _ in range(6):
        await live.desktop.ask_for_help(live.interview, "sound")
    with pytest.raises(SimulatorError) as refused:
        await live.desktop.ask_for_help(live.interview, "sound")
    assert refused.value.response.status_code == 429


async def test_after_a_while_the_support_address_is_offered(
    live: Help, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HV_HELP_ANSWER_SECONDS", "0")
    asked = await live.desktop.ask_for_help(live.interview, "computer")
    assert asked["help"]["overdue"]
