"""An interview in a browser over HTTP (Q132, ADR-0164): off until the organisation offers it and
a recruiter allows it for that interview, a client of its own that can't pass for the app, and
everything a browser can't look at shown as not checked."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.candidate_auth.browser_cookies import (
    INTERVIEW_CSRF_COOKIE,
    INTERVIEW_REFRESH_COOKIE,
)
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.browser import NEVER_SEEN
from hirevion_core.models import (
    AppCheck,
    CandidateDevice,
    Consent,
    Interview,
    InterviewSession,
    ProctorEvent,
)
from hirevion_core.reports.data import load_interview_data
from hirevion_core.reports.proctoring import process_events, session_summary
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

SITE = "https://candidate.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
MakeOrganization = Callable[[str], Awaitable[UUID]]
AUTH = "/candidate-auth/browser"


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


class Browser(DesktopClient):
    """What the page does: the same device key and proofs, the browser's own sign-in routes, and
    a cookie jar where the refresh token is."""

    origin: str | None = SITE

    def __init__(self, http: AsyncClient) -> None:
        super().__init__(http, base_url=SITE, app_version="Firefox 141")

    async def call(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> httpx.Response:
        headers = {"DPoP": self.proof(method, path, token), "User-Agent": "Mozilla/5.0 (test)"}
        if self.origin:
            headers["Origin"] = self.origin
        if csrf := self.http.cookies.get(INTERVIEW_CSRF_COOKIE):
            headers["X-CSRF-Token"] = csrf
        if token is not None:
            headers["Authorization"] = f"DPoP {token}"
        return await self.http.request(method, f"{SITE}/api/v1{path}", json=json, headers=headers)

    async def sign_in(self, email: str, password: str = PASSWORD) -> httpx.Response:
        about = {"name": "Firefox 141", "os": "macOS"}
        body = {"email": email, "password": password, "browser": about}
        answer = await self.call("POST", f"{AUTH}/login", json=body)
        if answer.status_code == 200 and answer.json()["status"] == "ok":
            self.access = answer.json()["access_token"]
        return answer


class Place:
    """One organisation with a candidate whose interview is open now."""

    def __init__(self, org: UUID, email: str, interview: UUID, admin: AsyncEngine) -> None:
        self.org, self.email, self.interview, self.admin = org, email, interview, admin
        self.id = str(interview)

    async def allow(self, allowed: bool = True, **policy: Any) -> None:
        async with self.admin.begin() as conn:
            await conn.execute(
                text("UPDATE interviews SET policy = policy || cast(:more AS jsonb) WHERE id = :i"),
                {"more": json.dumps({"browser": allowed, **policy}), "i": self.interview},
            )


@pytest.fixture
def make_place(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user: Any
) -> Callable[..., Awaitable[Place]]:
    async def make(name: str = "Acme", email: str | None = None) -> Place:
        org = await make_organization(name)
        recruiter = await make_user(org, roles=["recruiter"])
        seed = await seed_interview(
            admin_engine, app_db, org, recruiter, password=PASSWORD, settings=IDENTITY, email=email
        )
        return Place(org, seed.email, seed.interview_id, admin_engine)

    return make


@pytest.fixture
def browser_for(
    api: FastAPI, client_for: Callable[[FastAPI], AsyncClient]
) -> Callable[[], Browser]:
    return lambda: Browser(client_for(api))


async def started(browser: DesktopClient, place: Place, **values: Any) -> Any:
    """Consent, the checks and the start, as the page does them. `values` replaces checks."""
    briefing = await browser.briefing(place.id)
    results = {name: {"status": "pass", "value": None} for name in briefing["mandatory_checks"]}
    results |= {"displays": {"status": "skipped", "value": None}, **values}
    body = {
        "app_version": "Firefox 141",
        "os": "macOS",
        "results": [{"check": name, **result} for name, result in results.items()],
    }
    check = (await browser.interview("POST", place.id, "system-checks", body)).json()
    consent = await browser.consent(place.id, briefing["notice"])
    await browser.start(place.id, check["id"], consent["id"])
    return check


async def test_a_browser_is_refused_until_the_interview_allows_it(
    make_place: Any, browser_for: Any
) -> None:
    place, browser = await make_place(), browser_for()
    refused = await browser.sign_in(place.email)
    assert (refused.status_code, refused.json()["code"]) == (403, "browser-not-allowed")
    assert INTERVIEW_REFRESH_COOKIE not in browser.http.cookies

    await place.allow()
    answer = await browser.sign_in(place.email)
    assert answer.status_code == 200
    assert [i["attempt"] for i in answer.json()["interviews"]] == ["available"]

    # Taken back while they were signed in: neither a new token nor the one they hold starts it.
    await browser.session_token(place.id)
    await place.allow(False)
    profile = await browser.call("GET", "/candidate-auth/me", token=browser.access)
    assert [i["attempt"] for i in profile.json()["interviews"]] == ["needs_app"]
    with pytest.raises(SimulatorError) as error:
        await browser.session_token(place.id)
    assert error.value.code == "browser-not-allowed"
    with pytest.raises(SimulatorError) as error:
        await started(browser, place)
    assert (error.value.status, error.value.code) == (403, "browser-not-allowed")


async def test_the_refresh_token_is_only_ever_in_a_cookie_scripts_cannot_read(
    make_place: Any, browser_for: Any
) -> None:
    place, browser = await make_place(), browser_for()
    await place.allow()
    answer = await browser.sign_in(place.email)
    before = browser.http.cookies[INTERVIEW_REFRESH_COOKIE]
    assert "refresh" not in answer.text and before not in answer.text
    cookies = answer.headers.get_list("set-cookie")
    [refresh] = [c for c in cookies if c.startswith(INTERVIEW_REFRESH_COOKIE)]
    for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert part in refresh
    assert "Domain" not in refresh

    renewed = await browser.call("POST", f"{AUTH}/refresh")
    assert renewed.status_code == 200 and set(renewed.json()) == {
        "access_token",
        "token_type",
        "expires_in",
    }
    assert browser.http.cookies[INTERVIEW_REFRESH_COOKIE] != before

    # Without the device key the cookie is worth nothing, and the sign-in lives on.
    stolen = browser_for()
    stolen.http.cookies = browser.http.cookies
    refused = await stolen.call("POST", f"{AUTH}/refresh")
    assert (refused.status_code, refused.json()["code"]) == (401, "dpop-invalid")
    assert (await browser.call("POST", f"{AUTH}/refresh")).status_code == 200

    out = await browser.call("POST", f"{AUTH}/logout", token=renewed.json()["access_token"])
    assert out.status_code == 204
    assert INTERVIEW_REFRESH_COOKIE not in browser.http.cookies
    gone = await browser.call("POST", f"{AUTH}/refresh")
    assert (gone.status_code, gone.json()["code"]) == (401, "refresh-invalid")


async def test_another_site_and_a_missing_csrf_token_are_refused(
    make_place: Any, browser_for: Any
) -> None:
    place, browser = await make_place(), browser_for()
    await place.allow()
    browser.origin = "https://evil.example.test"
    assert (await browser.sign_in(place.email)).json()["code"] == "csrf-failed"
    browser.origin = None
    assert (await browser.sign_in(place.email)).json()["code"] == "csrf-failed"
    browser.origin = ORIGIN  # the recruiters' site isn't the candidate's either
    assert (await browser.sign_in(place.email)).json()["code"] == "csrf-failed"
    browser.origin = SITE
    await browser.sign_in(place.email)
    browser.http.cookies.delete(INTERVIEW_CSRF_COOKIE)
    assert (await browser.call("POST", f"{AUTH}/refresh")).json()["code"] == "csrf-failed"


async def test_a_browsers_key_never_passes_for_the_apps(
    make_place: Any, browser_for: Any, app_db: Database
) -> None:
    place, browser = await make_place(), browser_for()
    await place.allow()
    await browser.sign_in(place.email)
    # The app's own routes, with the browser's key and with its refresh token.
    browser.app_version = "1.4.0"
    with pytest.raises(SimulatorError) as error:
        await browser.login(place.email, PASSWORD)
    assert (error.value.status, error.value.code) == (401, "dpop-invalid")
    token = browser.http.cookies[INTERVIEW_REFRESH_COOKIE]
    as_app = await browser.call("POST", "/candidate-auth/refresh", json={"refresh_token": token})
    assert (as_app.status_code, as_app.json()["code"]) == (401, "dpop-invalid")
    async with app_db.tenant(place.org) as session:
        [device] = (await session.scalars(select(CandidateDevice))).all()
    assert (device.client, device.app["version"], device.app["os"]) == (
        "browser",
        "Firefox 141",
        "macOS",
    )


async def test_what_a_browser_cannot_check_is_kept_as_not_checked(
    make_place: Any, browser_for: Any, app_db: Database
) -> None:
    place, browser = await make_place(), browser_for()
    checks = ["camera", "microphone", "speaker", "screen_capture", "network", "displays"]
    await place.allow(mandatory_checks=[*checks, "privacy", "media_foundation"])
    await browser.sign_in(place.email)
    briefing = await browser.briefing(place.id)
    assert briefing["mandatory_checks"] == checks  # nothing of Windows itself is asked
    unknown = {"status": "pass", "value": "surface-unknown"}
    check = await started(browser, place, screen_capture=unknown)
    assert check["passed"] and check["failed_mandatory"] == []

    opened = await browser.open_proctor_session(place.id, "Firefox 141")
    beat = await browser.proctor_heartbeat(place.id, opened["proctor_session_id"])
    assert beat["app_check"] is None  # there is no app to ask
    async with app_db.tenant(place.org) as session:
        run = await session.get_one(InterviewSession, place.interview)
        assert run.client == "browser"
        assert run.not_checked == [*NEVER_SEEN, "displays", "whole_screen"]
        assert (await session.scalars(select(Consent.channel))).all() == ["browser"]
        assert (await session.scalars(select(AppCheck))).all() == []
        assert (await session.scalars(select(ProctorEvent))).all() == []
        interview = await session.get_one(Interview, place.interview)
        data = await load_interview_data(session, interview, with_transcript=False)
        [table] = [one for one in session_summary(data)["blocks"] if one["type"] == "facts"]
        facts = {row["label"]: row["value"] for row in table["rows"]}
        assert facts["Taken in"] == "A browser" and "Is it the app we released?" not in facts
        assert facts["What this leaves open"].startswith("Not checked in a browser: which programs")
        assert str(process_events(data)["note"]).startswith("Not checked:")


async def test_a_second_screen_the_browser_reports_still_fails_the_check(
    make_place: Any, browser_for: Any
) -> None:
    place, browser = await make_place(), browser_for()
    await place.allow(mandatory_checks=["camera", "displays"])
    await browser.sign_in(place.email)
    with pytest.raises(SimulatorError) as error:
        await started(browser, place, displays={"status": "fail", "value": "2"})
    assert error.value.code == "checks-incomplete"


async def test_production_asks_no_browser_for_an_app_check(
    make_place: Any, browser_for: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HV_ENVIRONMENT", "production")
    place, browser = await make_place(), browser_for()
    await place.allow()
    await browser.sign_in(place.email)
    await started(browser, place)
    # The app still has to show that it is one we released, for an interview that allows both.
    other = await make_place("Beta", "app-user@example.test")
    await other.allow()
    desktop = DesktopClient(browser_for().http, base_url=SITE)
    await desktop.login(other.email, PASSWORD)
    with pytest.raises(SimulatorError) as error:
        await started(desktop, other, displays={"status": "pass", "value": "1"})
    assert error.value.code == "app-check-needed"


async def test_another_organisations_interview_is_not_there_for_a_browser(
    make_place: Any, browser_for: Any
) -> None:
    mine, theirs = await make_place(), await make_place("Other")
    await mine.allow()
    await theirs.allow()
    browser = browser_for()
    await browser.sign_in(mine.email)
    with pytest.raises(SimulatorError) as error:
        await browser.session_token(theirs.id)
    assert (error.value.status, error.value.code) == (404, "interview-not-found")


# The recruiter's side: the organisation's switch, the choice when scheduling and after it.


async def test_a_recruiter_can_only_choose_what_the_organisation_offers(
    api: FastAPI,
    make_organization: MakeOrganization,
    make_user: Any,
    make_hiring: Any,
    signed_in: Any,
    audit_count: Any,
) -> None:
    org = await make_organization("Acme")
    recruiter_id = await make_user(org, roles=["recruiter"])
    recruiter = await signed_in(org, recruiter_id)
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    hiring = await make_hiring(org, recruiter_id=recruiter_id)
    body = {
        "application_id": str(hiring.application_id),
        "template_id": str(hiring.template_id),
        "starts_at": "2030-01-05T04:30:00Z",
        "expires_at": "2030-01-08T04:30:00Z",
    }
    settings = "/api/v1/organization/candidate-access"
    assert (await admin.get(settings)).json() == {
        "new_device_otp": True,
        "browser_interviews": False,
    }
    refused = await recruiter.post("/api/v1/interviews", json={**body, "browser": True})
    assert (refused.status_code, refused.json()["code"]) == (422, "browser-not-offered")

    made = (await recruiter.post("/api/v1/interviews", json=body)).json()
    assert made["browser"] is False and made["policy"]["browser"] is False
    change = f"/api/v1/interviews/{made['id']}/browser"
    refused = await recruiter.put(change, json={"allowed": True})
    assert (refused.status_code, refused.json()["code"]) == (422, "browser-not-offered")

    saved = await admin.put(settings, json={"browser_interviews": True})
    assert saved.json() == {"new_device_otp": True, "browser_interviews": True}
    assert (await recruiter.get("/api/v1/interview-defaults")).json()["browser_interviews"] is True
    changed = (await recruiter.put(change, json={"allowed": True})).json()
    assert changed["browser"] is True
    assert changed["events"][-1]["action"] == "browser_allowed"
    assert await audit_count(org, "interview.browser_allowed") == 1

    # Switched off again: an interview that was promised keeps it, and it can still be taken back.
    await admin.put(settings, json={"browser_interviews": False})
    assert (await recruiter.get(f"/api/v1/interviews/{made['id']}")).json()["browser"] is True
    back = (await recruiter.put(change, json={"allowed": False})).json()
    assert back["browser"] is False and back["events"][-1]["action"] == "browser_not_allowed"

    stranger = await make_organization("Other")
    other = await signed_in(stranger, await make_user(stranger, roles=["recruiter"]))
    assert (await other.put(change, json={"allowed": True})).status_code == 404


async def test_the_recruiter_reads_what_was_not_checked(
    make_place: Any, browser_for: Any, make_user: Any, signed_in: Any
) -> None:
    place, browser = await make_place(), browser_for()
    await place.allow()
    recruiter = await signed_in(place.org, await make_user(place.org, roles=["org_admin"]))
    before = (await recruiter.get(f"/api/v1/proctoring/{place.id}")).json()
    assert before["browser"] is None
    await browser.sign_in(place.email)
    await started(browser, place)
    report = (await recruiter.get(f"/api/v1/proctoring/{place.id}")).json()
    assert report["browser"] == {"not_checked": [*NEVER_SEEN, "displays"]}
    assert report["app_check"] is None
