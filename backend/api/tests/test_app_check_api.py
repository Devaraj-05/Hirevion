"""The server's app check over HTTP (C9, ADR-0115): a released app is recognised, a changed one
and one that lies are noticed, and a production server starts only with a released one."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.models import AppCheck, ProctorEvent
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
VERSION = "7.4.0"
GENUINE = hashlib.sha256(VERSION.encode()).hexdigest()
MakeOrganization = Callable[[str], Awaitable[UUID]]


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


@pytest.fixture
async def release(admin_engine: AsyncEngine) -> AsyncIterator[Callable[..., Awaitable[None]]]:
    """Registers a release (they belong to the platform, not to a tenant) and removes it."""
    made: list[UUID] = []

    async def make(version: str = VERSION, **fields: Any) -> None:
        values = {"sha": GENUINE, "status": "published", **fields}
        made.append(uuid7())
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO desktop_releases (id, version, channel, arch, url, signature, "
                    "executable_sha256, notes, status, rollout_percent) VALUES (:id, :version, "
                    "'stable', 'x64', 'https://example.test/app.exe', 'sig', :sha, '', :status, "
                    "100)"
                ),
                {"id": made[-1], "version": version, **values},
            )

    yield make
    async with admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM desktop_releases WHERE id = ANY(:ids)"), {"ids": made})


class Desk:
    def __init__(self, org: UUID, interview: UUID, desktop: DesktopClient, db: Database) -> None:
        self.org, self.interview, self.desktop, self.db = org, interview, desktop, db
        self.id = str(interview)
        self.session_id = ""

    async def check(self, nonce: str | None = None, **says: Any) -> Any:
        return await self.desktop.app_check(self.id, nonce, **says)

    async def start(self) -> None:
        briefing = await self.desktop.briefing(self.id)
        check = await self.desktop.system_check(self.id, briefing["mandatory_checks"])
        consent = await self.desktop.consent(self.id, briefing["notice"])
        await self.desktop.start(self.id, check["id"], consent["id"])
        opened = await self.desktop.open_proctor_session(self.id)
        self.session_id = opened["proctor_session_id"]

    async def beat(self, **says: Any) -> Any:
        return await self.desktop.proctor_heartbeat(self.id, self.session_id, **says)

    async def rows(self) -> list[AppCheck]:
        async with self.db.tenant(self.org) as session:
            found = await session.scalars(select(AppCheck).order_by(AppCheck.checked_at))
            return list(found)

    async def findings(self) -> list[tuple[str, str]]:
        async with self.db.tenant(self.org) as session:
            found = await session.scalars(select(ProctorEvent).order_by(ProctorEvent.started_at))
            return [(e.event, str(e.details.get("reason"))) for e in found]


@pytest.fixture
async def desk(
    api: FastAPI,
    client_for: Callable[[FastAPI], AsyncClient],
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> Desk:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine, app_db, org, recruiter, password=PASSWORD, settings=IDENTITY
    )
    desktop = DesktopClient(client_for(api), base_url=BASE, app_version=VERSION)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    return Desk(org, seed.interview_id, desktop, app_db)


async def test_a_released_app_is_verified_and_kept(desk: Desk, release: Any) -> None:
    await release()
    answer = await desk.check()
    assert answer == {
        "outcome": "verified",
        "reasons": [],
        "may_start": True,
        "minimum_version": None,
        "download_url": None,
    }
    (row,) = await desk.rows()
    assert (row.outcome, row.app_version, row.arch, row.signature) == (
        "verified",
        VERSION,
        "x64",
        "none",
    )
    assert row.release_id is not None and not row.during_interview
    assert abs(row.clock_offset_seconds or 0) <= 1


@pytest.mark.parametrize(
    ("registered", "says", "outcome", "reasons"),
    [
        ({}, {"executable_sha256": "0" * 64}, "altered", ["fingerprint_differs"]),
        ({}, {"signature": "invalid"}, "altered", ["signature_broken"]),
        ({"sha": None}, {}, "unknown_build", ["no_fingerprint_registered"]),
        ({"status": "withdrawn"}, {}, "unknown_build", ["release_withdrawn"]),
        ({}, {"version": "7.4.1"}, "unknown_build", ["version_not_registered"]),
        ({}, {"debugger": True}, "verified", ["debugger"]),
        ({}, {"environment": ["WEBVIEW2_X"]}, "verified", ["webview_overrides"]),
        ({}, {"clock": 0.0}, "verified", ["clock_differs"]),
    ],
)
async def test_what_the_answer_says_decides(
    desk: Desk, release: Any, registered: Any, says: Any, outcome: str, reasons: list[str]
) -> None:
    await release(**registered)
    answer = await desk.check(**says)
    assert (answer["outcome"], answer["reasons"]) == (outcome, reasons)
    # A development server lets any build in, and keeps what it was.
    assert answer["may_start"] is True
    assert [row.outcome for row in await desk.rows()] == [outcome]


async def test_an_app_under_the_oldest_allowed_version_must_update_first(
    desk: Desk, release: Any, admin_engine: AsyncEngine
) -> None:
    await release()
    async with admin_engine.begin() as conn:
        before = (
            await conn.execute(
                text(
                    "SELECT minimum_version, download_url FROM desktop_channels "
                    "WHERE channel = 'stable'"
                )
            )
        ).one()
        await conn.execute(
            text(
                "UPDATE desktop_channels SET minimum_version = '7.5.0', "
                "download_url = 'https://example.test/get' WHERE channel = 'stable'"
            )
        )
    try:
        answer = await desk.check()
    finally:
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE desktop_channels SET minimum_version = :minimum, download_url = :url "
                    "WHERE channel = 'stable'"
                ),
                {"minimum": before.minimum_version, "url": before.download_url},
            )
    assert (answer["outcome"], answer["may_start"]) == ("outdated", False)
    assert answer["minimum_version"] == "7.5.0"
    assert answer["download_url"] == "https://example.test/get"


async def test_a_number_counts_once_for_one_interview_and_one_device(
    desk: Desk, release: Any
) -> None:
    await release()
    path = f"/interviews/{desk.id}/app-check"
    asked = await desk.desktop.session_call("POST", desk.id, f"{path}/challenge")
    nonce = asked.json()["nonce"]
    await desk.check(nonce)

    async def refused(statement: str) -> str:
        said = await desk.desktop.session_call("POST", desk.id, path, {"statement": statement})
        assert said.status_code == 422, said.text
        return str(said.json()["code"])

    say = desk.desktop.app_statement
    assert await refused(say(desk.id, nonce)) == "app-check-stale"  # used already
    assert await refused(say(desk.id, "never asked")) == "app-check-stale"
    fresh = (await desk.desktop.session_call("POST", desk.id, f"{path}/challenge")).json()["nonce"]
    assert await refused(say(str(uuid7()), fresh)) == "app-check-invalid"
    assert await refused(say(desk.id, fresh, iat=0)) == "app-check-stale"
    other = DesktopClient(desk.desktop.http, base_url=BASE)
    assert await refused(other.app_statement(desk.id, fresh)) == "app-check-invalid"
    assert await refused("not a statement") == "app-check-invalid"
    assert len(await desk.rows()) == 1


async def test_a_production_server_starts_only_with_a_released_app(
    desk: Desk, release: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HV_ENVIRONMENT", "production")
    monkeypatch.setenv("HV_APP_CHECK", "record")  # no setting weakens production
    await release()

    async def refused() -> str:
        with pytest.raises(SimulatorError) as error:
            await desk.start()
        assert error.value.status == 409
        return error.value.code

    assert await refused() == "app-check-needed"
    changed = await desk.check(executable_sha256="0" * 64)
    assert changed["may_start"] is False
    assert await refused() == "app-not-verified"
    assert (await desk.check())["may_start"] is True
    await desk.start()

    # Once it has begun nothing keeps the candidate out: what the app is now is only kept.
    changed = await desk.check(executable_sha256="0" * 64)
    assert (changed["outcome"], changed["may_start"]) == ("altered", True)
    await desk.start()


async def test_it_is_asked_again_during_the_interview(
    desk: Desk, release: Any, admin_engine: AsyncEngine
) -> None:
    await release()
    await desk.check()
    await desk.start()
    # Checked just before the start: nothing to ask yet.
    assert (await desk.beat())["app_check"] is None

    async def minutes_pass(minutes: int) -> None:
        """Moves everything the check remembers back in time."""
        async with admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE app_checks SET checked_at = checked_at - make_interval(mins => :m)"),
                {"m": minutes},
            )
            row = (
                await conn.execute(
                    text("SELECT id, observed FROM proctor_sessions WHERE interview_id = :i"),
                    {"i": desk.interview},
                )
            ).one()
            held = dict(row.observed["app_check"])
            for key in ("through", "asked_at", "last_at"):
                if held.get(key):
                    moved = datetime.fromisoformat(held[key]) - timedelta(minutes=minutes)
                    held[key] = moved.astimezone(UTC).isoformat()
            await conn.execute(
                text(
                    "UPDATE proctor_sessions SET observed = jsonb_set(observed, '{app_check}', "
                    "CAST(:held AS jsonb)) WHERE id = :id"
                ),
                {"held": json.dumps(held), "id": row.id},
            )

    await minutes_pass(11)
    nonce = (await desk.beat())["app_check"]
    assert nonce and (await desk.beat())["app_check"] is None  # asked once
    assert (await desk.check(nonce))["outcome"] == "verified"
    await desk.beat()
    assert await desk.findings() == []

    # The program changes during the interview: told at once, and once only.
    await minutes_pass(11)
    nonce = (await desk.beat())["app_check"]
    await desk.check(nonce, executable_sha256="1" * 64)
    await desk.beat()
    await desk.beat()
    assert await desk.findings() == [("CLIENT_INTEGRITY_WARNING", "app_altered")]

    # Then it stops answering.
    await minutes_pass(11)
    assert (await desk.beat())["app_check"]
    await minutes_pass(3)
    await desk.beat()
    assert await desk.findings() == [
        ("CLIENT_INTEGRITY_WARNING", "app_altered"),
        ("TELEMETRY_GAP", "app_unanswered"),
    ]
    assert [row.outcome for row in await desk.rows()] == [
        "verified",
        "verified",
        "altered",
        "unanswered",
    ]


async def test_an_older_app_that_never_answers_is_only_noted(desk: Desk) -> None:
    await desk.start()
    assert (await desk.beat())["app_check"]
    assert (await desk.beat())["app_check"] is None
    assert await desk.findings() == [] and await desk.rows() == []
