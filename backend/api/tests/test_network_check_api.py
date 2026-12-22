"""The desktop's measured network check over HTTP (Q19, ADR-0110): the upload is counted and
dropped, the test room is short-lived, and only the interview's own desktop may use either."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.desktop.network_check import UPLOAD_MAX_BYTES, CheckRoom
from hirevion_core.interview_session.media import FakeMedia
from hirevion_interview_simulator.client import DesktopClient

from .test_interview_session_api import BASE, IDENTITY, ORIGIN, desktop_for, seeded

pytestmark = pytest.mark.db
MakeOrganization = Callable[[str], Awaitable[UUID]]


@pytest.fixture
def media() -> FakeMedia:
    return FakeMedia()


@pytest.fixture
def api(app_db: Database, valkey: Redis, media: FakeMedia) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),
        media=media,
    )


@pytest.fixture
def client(api: FastAPI, client_for: Callable[[FastAPI], AsyncClient]) -> AsyncClient:
    return client_for(api)


async def upload(desktop: DesktopClient, interview: str, body: bytes) -> httpx.Response:
    path = f"/interviews/{interview}/network-check/upload"
    token = desktop.session_tokens[interview]
    return await desktop.http.post(
        f"{BASE}/api/v1{path}",
        content=body,
        headers={
            "DPoP": desktop.proof("POST", path, token),
            "Authorization": f"DPoP {token}",
            "Content-Type": "application/octet-stream",
        },
    )


async def test_the_upload_is_measured_and_nothing_is_kept(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)

    async def rows() -> dict[str, int]:
        tables = ("audit_logs", "system_check_results", "interview_events", "outbox_events")
        async with admin_engine.connect() as connection:
            counts = {}
            for table in tables:
                query = text(f"SELECT count(*) FROM {table}")  # noqa: S608 (fixed names)
                counts[table] = await connection.scalar(query) or 0
            return counts

    before = await rows()
    answer = await upload(desktop, interview, os.urandom(300_000))
    assert answer.status_code == 200, answer.text
    assert answer.json()["received_bytes"] == 300_000
    assert answer.json()["duration_ms"] >= 0
    assert "iv-netup" in answer.headers["RateLimit-Policy"]
    assert await rows() == before


async def test_more_than_four_megabytes_is_refused(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    assert (await upload(desktop, interview, bytes(UPLOAD_MAX_BYTES))).status_code == 200
    too_big = await upload(desktop, interview, bytes(UPLOAD_MAX_BYTES + 1))
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "payload-too-large"


async def test_measuring_over_and_over_is_limited(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    statuses = [(await upload(desktop, interview, b"x")).status_code for _ in range(26)]
    assert statuses[:24] == [200] * 24
    assert statuses[-1] == 429


async def test_only_the_interviews_own_desktop_may_measure(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview, other = str(seed.interview_id), str(uuid4())
    for action in ("upload", "room"):
        path = f"{BASE}/api/v1/interviews/{interview}/network-check/{action}"
        assert (await client.post(path)).status_code == 401
        # The token names its interview: it opens nothing for another one.
        desktop.session_tokens[other] = desktop.session_tokens[interview]
        refused = await desktop.interview("POST", other, f"network-check/{action}")
        assert refused.status_code in (401, 403), refused.text


async def test_a_taken_interview_measures_nothing(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    async with admin_engine.begin() as connection:
        await connection.execute(
            text("UPDATE interviews SET status = 'completed' WHERE id = :id"), {"id": interview}
        )
    for action in ("upload", "room"):
        answer = await desktop.interview("POST", interview, f"network-check/{action}")
        assert answer.status_code == 409
        assert answer.json()["code"] == "interview-already-taken"


async def test_the_test_room_is_given_twice_and_media_problems_say_so(
    client: AsyncClient,
    api: FastAPI,
    media: FakeMedia,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)

    media.fail = True
    down = await desktop.interview("POST", interview, "network-check/room")
    assert down.status_code == 503
    assert down.json()["code"] == "media-unavailable"

    # A server without a media server (the simulator): nothing to join, and no error.
    media.fail = False
    none = await desktop.interview("POST", interview, "network-check/room")
    assert none.status_code == 200
    assert none.json()["livekit_url"] is None and none.json()["sender_token"] is None

    opened: list[UUID] = []

    class Rooms:
        async def open(self, interview_id: UUID) -> CheckRoom:
            opened.append(interview_id)
            soon = datetime.now(UTC) + timedelta(minutes=2)
            return CheckRoom("wss://livekit.example.test", "speak", "listen", soon)

    api.state.network_check_rooms = Rooms()
    room = (await desktop.interview("POST", interview, "network-check/room")).json()
    assert opened == [seed.interview_id]
    assert (room["sender_token"], room["receiver_token"]) == ("speak", "listen")
    # The interview itself is untouched: no room of its own, no agent.
    assert media.rooms == [] and media.dispatches == []
