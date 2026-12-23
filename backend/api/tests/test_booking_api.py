"""Times candidates choose from, over HTTP (Q109; ADR-0122): the recruiter offers, the candidate
chooses in the portal, and both get the interview as a calendar file (Q40)."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings

pytestmark = pytest.mark.db

PORTAL = "https://candidate.hirevion.localhost"
PASSWORD = "a long candidate passphrase"  # noqa: S105 (a test password)
NOW = datetime.now(UTC).replace(second=0, microsecond=0)
FIRST, SECOND = NOW + timedelta(days=2), NOW + timedelta(days=2, hours=1)


@pytest.fixture
async def portal(api: FastAPI) -> AsyncIterator[Callable[[], AsyncClient]]:
    """Makes browser-like clients on the portal's host, sending its Origin."""
    clients: list[AsyncClient] = []

    def make() -> AsyncClient:
        transport = ASGITransport(app=api, raise_app_exceptions=False)
        client = AsyncClient(transport=transport, base_url=PORTAL, headers={"Origin": PORTAL})
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


async def post(client: AsyncClient, path: str, body: Any = None) -> Response:
    csrf = client.cookies.get(PORTAL_CSRF_COOKIE)
    return await client.post(
        f"/api/v1{path}", json=body, headers={"X-CSRF-Token": csrf} if csrf else {}
    )


async def mailed(admin_engine: AsyncEngine, to: str) -> str:
    """The token of the invitation's link."""
    async with admin_engine.connect() as conn:
        payload = await conn.scalar(
            text("SELECT payload FROM outbox_events WHERE topic = 'mail' AND payload->>'to' = :to"),
            {"to": to},
        )
    found = re.search(
        r"/invitation/([\w-]+)", opened_context(load_mail_settings(), payload)["account_link"]
    )
    assert found is not None
    return found[1]


def offer(**extra: Any) -> dict[str, Any]:
    return {
        "timezone": "Asia/Kolkata",
        "slot_minutes": 45,
        "times": [FIRST.isoformat(), SECOND.isoformat()],
        **extra,
    }


def at(value: str) -> datetime:
    return datetime.fromisoformat(value)


@pytest.fixture
async def scene(
    portal,
    signed_in,
    make_organization,
    make_user,
    make_hiring,
    admin_engine,
) -> dict[str, Any]:
    """A recruiter who offered two times, and the candidate signed in to the portal."""
    org: UUID = await make_organization("Acme")
    user = await make_user(org, roles=["recruiter"])
    recruiter: AsyncClient = await signed_in(org, user)
    hiring = await make_hiring(org, recruiter_id=user)
    made = await recruiter.post(
        "/api/v1/interviews/bulk",
        json={
            "application_ids": [str(hiring.application_id)],
            "duration_minutes": 45,
            "booking": offer(),
        },
    )
    assert made.status_code == 200, made.text
    [interview] = made.json()["created"]
    candidate: AsyncClient = portal()
    token = await mailed(admin_engine, interview["candidate_email"])
    chosen = await post(
        candidate, "/portal/auth/password/set", {"token": token, "password": PASSWORD}
    )
    assert chosen.status_code == 204, chosen.text
    return {
        "recruiter": recruiter,
        "candidate": candidate,
        "hiring": hiring,
        "interview": interview,
        "org": org,
    }


async def test_a_recruiter_offers_times_and_the_candidate_chooses_one(scene) -> None:
    recruiter, candidate, interview = scene["recruiter"], scene["candidate"], scene["interview"]
    assert interview["booking"]["booked"] is False and interview["calendar"] is None
    path = f"/portal/interviews/{interview['id']}"
    [listed] = (await candidate.get("/api/v1/portal/interviews")).json()["interviews"]
    assert listed["booking"] == {"booked": False, "change_until": None, "no_time_at": None}
    assert listed["can_take"] is False
    assert (await candidate.get(f"/api/v1{path}/calendar.ics")).status_code == 409

    free = (await candidate.get(f"/api/v1{path}/times")).json()
    assert [at(one["starts_at"]) for one in free["free"]] == [FIRST, SECOND]
    chosen = await post(
        candidate, f"{path}/times", {"time_id": free["free"][1]["id"], "timezone": "Europe/London"}
    )
    assert chosen.status_code == 200, chosen.text
    assert at(chosen.json()["booked"]["starts_at"]) == SECOND and chosen.json()["can_change"]

    [listed] = (await candidate.get("/api/v1/portal/interviews")).json()["interviews"]
    assert listed["timezone"] == "Europe/London" and listed["booking"]["booked"] is True
    assert "calendar.google.com" in listed["calendar"]["google"]
    file = await candidate.get(f"/api/v1{path}/calendar.ics")
    assert file.headers["content-type"].startswith("text/calendar")
    assert "METHOD:PUBLISH" in file.text and f"DTSTART:{SECOND:%Y%m%dT%H%M%SZ}" in file.text

    seen = (await recruiter.get(f"/api/v1/interviews/{interview['id']}")).json()
    assert at(seen["starts_at"]) == SECOND and seen["booking"]["booked"] is True
    assert "outlook.office.com" in seen["calendar"]["outlook"]
    theirs = await recruiter.get(f"/api/v1/interviews/{interview['id']}/calendar.ics")
    assert "Asha Rao" in theirs.text and theirs.headers["cache-control"] == "no-store"
    [page] = (await recruiter.get(f"/api/v1/jobs/{interview['job_id']}/booking-pages")).json()
    assert [len(one["people"]) for one in page["times"]] == [0, 1]
    assert (page["free"], page["choosing"], page["is_open"]) == (1, 0, True)

    csrf = candidate.cookies.get(PORTAL_CSRF_COOKIE)
    given = await candidate.delete(f"/api/v1{path}/times", headers={"X-CSRF-Token": csrf})
    assert given.status_code == 200, given.text
    assert given.json()["booked"] is None and len(given.json()["free"]) == 2


async def test_none_suits_and_then_a_new_time_does(scene) -> None:
    recruiter, candidate, interview = scene["recruiter"], scene["candidate"], scene["interview"]
    path = f"/portal/interviews/{interview['id']}/times"
    told = await post(candidate, f"{path}/none", {"note": "Evenings only"})
    assert told.status_code == 200, told.text
    [seen] = (await recruiter.get("/api/v1/interviews?status_group=upcoming")).json()["items"]
    assert seen["booking"]["no_time_note"] == "Evenings only"
    page_id = seen["booking"]["page_id"]
    evening = NOW + timedelta(days=5)
    added = await recruiter.post(
        f"/api/v1/booking-pages/{page_id}/times", json={"times": [evening.isoformat()]}
    )
    assert added.status_code == 200, added.text
    assert len(added.json()["times"]) == 3 and added.json()["no_time"] == 0
    again = await recruiter.post(
        f"/api/v1/booking-pages/{page_id}/times", json={"times": [evening.isoformat()]}
    )
    assert again.status_code == 422 and again.json()["code"] == "no-times"
    first = added.json()["times"][0]["id"]
    left = await recruiter.delete(f"/api/v1/booking-pages/{page_id}/times/{first}")
    assert left.status_code == 200 and len(left.json()["times"]) == 2
    closed = await recruiter.patch(f"/api/v1/booking-pages/{page_id}", json={"is_open": False})
    assert closed.json()["is_open"] is False and closed.json()["free"] == 0
    view = (await candidate.get(f"/api/v1{path}")).json()
    assert view["free"] == [] and view["choose_until"] is None


async def test_what_an_offer_comes_to_is_shown_before_anyone_gets_it(scene) -> None:
    recruiter = scene["recruiter"]
    day = (NOW + timedelta(days=7)).date()
    pattern = {
        "weekdays": [day.weekday()],
        "first_day": day.isoformat(),
        "last_day": day.isoformat(),
        "opens": "10:00",
        "closes": "12:30",
        "gap_minutes": 15,
    }
    body = {**offer(times=[]), "pattern": pattern}
    shown = await recruiter.post("/api/v1/booking-pages/preview", json=body)
    assert shown.status_code == 200, shown.text
    assert len(shown.json()["times"]) == 2
    bad = await recruiter.post(
        "/api/v1/booking-pages/preview", json={**body, "timezone": "Mars/Olympus"}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid-timezone"


@pytest.mark.parametrize(
    "ways",
    [
        {},
        {"starts_at": FIRST.isoformat()},
        {"starts_at": FIRST.isoformat(), "expires_at": SECOND.isoformat(), "booking": offer()},
        {"booking": offer(), "booking_page_id": str(uuid4())},
    ],
)
async def test_an_interview_has_a_window_or_times_to_choose_from(scene, ways) -> None:
    answer = await scene["recruiter"].post(
        "/api/v1/interviews/bulk",
        json={"application_ids": [str(scene["hiring"].application_id)], **ways},
    )
    assert answer.status_code == 422


async def test_another_organisation_and_another_candidate_find_nothing(
    scene,
    portal,
    signed_in,
    make_organization,
    make_user,
) -> None:
    interview = scene["interview"]
    other = await make_organization("Bolt")
    stranger = await signed_in(other, await make_user(other, roles=["recruiter"]))
    page_id = interview["booking"]["page_id"]
    assert (await stranger.get(f"/api/v1/jobs/{interview['job_id']}/booking-pages")).json() == []
    for answer in (
        await stranger.patch(f"/api/v1/booking-pages/{page_id}", json={"is_open": False}),
        await stranger.post(
            f"/api/v1/booking-pages/{page_id}/times", json={"times": [FIRST.isoformat()]}
        ),
        await stranger.get(f"/api/v1/interviews/{interview['id']}/calendar.ics"),
        await scene["candidate"].get(f"/api/v1/portal/interviews/{uuid4()}/times"),
    ):
        assert answer.status_code == 404
    nobody = portal()
    assert (
        await nobody.get(f"/api/v1/portal/interviews/{interview['id']}/times")
    ).status_code == 401
