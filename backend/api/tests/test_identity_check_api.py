"""Who takes the interview (Q124; ADR-0162), over HTTP: the photos before the start, the stills
during it, the comparison by a person, and how all of it goes away again."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.governance.retention import sweep
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity_check import service
from hirevion_core.identity_check.rules import rule_for_new_interview
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.models import (
    Application,
    AuditLog,
    IdentityCheck,
    IdentityPhoto,
    Interview,
    InterviewEvent,
    LegalHold,
    User,
)
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
PORTAL = "https://candidate.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN, candidate_origin=PORTAL)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
NEEDED = ("driving_licence", "voter_id", "pan_card", "passport", "other")


def segment(marker: int, body: bytes) -> bytes:
    return bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2, "big") + body


def picture(name: str) -> bytes:
    """A JPEG by its structure, with a place in its EXIF data that must not be kept."""
    size = (720).to_bytes(2, "big") + (1280).to_bytes(2, "big")
    return (
        b"\xff\xd8"
        + segment(0xE1, b"Exif\x00\x00 28.61N 77.20E")
        + segment(0xC0, b"\x08" + size + b"\x01\x01\x11\x00")
        + segment(0xDA, b"\x01\x01\x00\x00\x3f\x00")
        + name.encode()
        + b"\xff\xd9"
    )


@dataclass
class Files:
    """Storage in memory."""

    kept: dict[str, bytes] = field(default_factory=dict)

    async def put(self, path: Any, data: bytes, content_type: str) -> None:
        self.kept[str(path)] = data

    async def get(self, path: Any) -> bytes:
        return self.kept[str(path)]

    async def delete(self, path: Any) -> None:
        self.kept.pop(str(path), None)


Team = Callable[..., Awaitable[Response]]


@dataclass
class Scene:
    org: UUID
    interview: str
    desktop: DesktopClient
    portal: AsyncClient
    team: Team
    as_role: Callable[[str], Awaitable[Team]]
    db: Database
    files: Files

    async def agree(self, *refused: str) -> dict[str, Any]:
        notice = (await self.desktop.briefing(self.interview))["notice"]
        items = [
            {"purpose": item["purpose"], "accepted": item["purpose"] not in refused}
            for item in notice["items"]
        ]
        body = {"notice_version": notice["version"], "items": items}
        answered = await self.desktop.interview("POST", self.interview, "consents", body)
        assert answered.status_code == 201, answered.text
        found: dict[str, Any] = answered.json()
        assert found["complete"], found
        return found

    async def start(self, consent: dict[str, Any]) -> None:
        briefing = await self.desktop.briefing(self.interview)
        check = await self.desktop.system_check(self.interview, briefing["mandatory_checks"])
        await self.desktop.start(self.interview, check["id"], consent["id"])

    async def send(self, kind: str, name: str | None = None, **about: Any) -> Response:
        return await self.desktop.identity_photo(
            self.interview, kind, picture(name or kind), **about
        )

    async def both(self) -> None:
        quality = {"brightness": 0.52, "sharpness": 140.0, "faces": 1}
        face = await self.send("face", quality=quality)
        assert face.status_code == 201, face.text
        document = await self.send("document", document_type="voter_id", covered=True)
        assert document.status_code == 201, document.text

    async def held(self) -> dict[str, Any]:
        """An interview with its two photos and three stills, finished."""
        consent = await self.agree()
        await self.both()
        await self.start(consent)
        for kind in ("start", "middle", "end"):
            sent = await self.send(kind)
            assert sent.status_code == 201, sent.text
        await self.finish()
        return consent

    async def finish(self) -> None:
        async with self.db.tenant(self.org) as session:
            interview = await session.get_one(Interview, UUID(self.interview))
            interview.status, interview.ended_at = "completed", datetime.now(UTC)

    async def seen(self) -> dict[str, Any]:
        got = await self.team("GET", f"/interviews/{self.interview}/identity-check")
        assert got.status_code == 200, got.text
        return dict(got.json())

    async def decide(self, outcome: str, note: str = "", method: str = "photos") -> Response:
        return await self.team(
            "POST",
            f"/interviews/{self.interview}/identity-check/decision",
            {"outcome": outcome, "note": note, "method": method},
        )

    async def withdraw(self, *purposes: str) -> Response:
        return await self.portal.post(
            f"/api/v1/portal/consent/{self.interview}/withdraw",
            json={"purposes": list(purposes)},
            headers={"X-CSRF-Token": self.portal.cookies.get(PORTAL_CSRF_COOKIE) or ""},
        )

    async def sweep(self, days: int) -> int:
        async with self.db.tenant(self.org) as session:
            now = datetime.now(UTC) + timedelta(days=days)
            report = await sweep(session, self.org, now=now, blobs=self.files)
            return report.rows["identity_photos"]


@pytest.fixture
async def scene(
    app_db: Database,
    valkey: Redis,
    client_for: Callable[[FastAPI], AsyncClient],
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_user: Any,
) -> Scene:
    files = Files()
    api = create_app(
        ApiSettings(
            allowed_origins=ORIGIN, portal_origins=PORTAL, run_workers=False, ip_rate_limit=100_000
        ),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),
        media=FakeMedia(),
        storage=files,  # type: ignore[arg-type]
    )
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine, app_db, org, recruiter, password=PASSWORD, settings=IDENTITY
    )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, seed.interview_id)
        interview.policy = {
            **interview.policy,
            "identity_check": {"mode": "photo_and_id", "documents": list(NEEDED)},
        }
    desktop = DesktopClient(client_for(api), base_url=BASE)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    portal = client_for(api)
    portal.base_url = PORTAL  # type: ignore[assignment]
    portal.headers["Origin"] = PORTAL
    signed_in = await portal.post(
        "/api/v1/portal/auth/login", json={"email": seed.email, "password": PASSWORD}
    )
    assert signed_in.status_code == 204, signed_in.text

    async def team_for(user: UUID, organization: UUID) -> Team:
        async with app_db.tenant(organization) as session:
            token, csrf, _ = await create_session(
                session,
                user_id=user,
                organization_id=organization,
                ip=None,
                user_agent=None,
                settings=IDENTITY,
                now=datetime.now(UTC),
            )
        web = client_for(api)

        async def call(method: str, path: str, body: Any = None) -> Response:
            cookies = f"{SESSION_COOKIE}={token}; {CSRF_COOKIE}={csrf}"
            headers = {"Origin": ORIGIN, "Cookie": cookies, "X-CSRF-Token": csrf}
            return await web.request(method, f"/api/v1{path}", json=body, headers=headers)

        return call

    async def as_role(role: str) -> Team:
        if role == "another organisation":
            other = await make_organization("Other")
            return await team_for(await make_user(other, roles=["org_admin"]), other)
        user = await make_user(org, roles=[role])
        if role == "recruiter":  # as invited: their own jobs only
            async with app_db.tenant(org) as session:
                (await session.get_one(User, user)).access_scope = "own"
        return await team_for(user, org)

    return Scene(
        org,
        str(seed.interview_id),
        desktop,
        portal,
        await team_for(recruiter, org),
        as_role,
        app_db,
        files,
    )


async def test_the_interview_starts_once_both_photos_are_there(scene: Scene) -> None:
    asked = (await scene.desktop.briefing(scene.interview))["identity_check"]
    assert asked == {
        "mode": "photo_and_id",
        "documents": list(NEEDED),
        "taken": [],
        "other_way": False,
    }
    early = await scene.send("face")
    assert early.status_code == 409 and early.json()["code"] == "consents-missing"
    consent = await scene.agree()
    with pytest.raises(SimulatorError, match="identity-check-missing"):
        await scene.start(consent)
    assert (await scene.send("face")).json()["taken"] == ["face"]
    with pytest.raises(SimulatorError, match="identity-check-missing"):
        await scene.start(consent)
    unknown = await scene.send("document", document_type="aadhaar", covered=True)
    assert unknown.status_code == 422 and unknown.json()["code"] == "document-not-accepted"
    assert (await scene.send("start")).json()["code"] == "interview-not-running"
    await scene.both()
    await scene.start(consent)
    late = await scene.send("face")
    assert late.status_code == 409 and late.json()["code"] == "interview-started"


async def test_the_pictures_are_encrypted_and_carry_no_place(scene: Scene) -> None:
    await scene.agree()
    await scene.both()
    again = await scene.send("face", "a better photo")
    assert again.status_code == 201
    assert len(scene.files.kept) == 2  # the first photo went when it was taken again
    for path, data in scene.files.kept.items():
        assert f"/interviews/{scene.interview}/identity/" in path
        assert not data.startswith(b"\xff\xd8") and b"77.20E" not in data
        assert b"document" not in data and b"a better photo" not in data


async def test_a_picture_that_could_not_be_recorded_is_not_left_behind(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    await scene.agree()
    first = await scene.send("face", "first")
    assert first.status_code == 201, first.text
    kept = dict(scene.files.kept)

    async def fails(*_: object, **__: object) -> None:
        raise RuntimeError("the database went away")

    with monkeypatch.context() as broken:
        broken.setattr(service, "record_event", fails)
        answered = await scene.send("face", "second")
        assert answered.status_code == 500, answered.text
    # Neither a picture nobody knows of, nor the earlier one gone.
    assert scene.files.kept == kept

    again = await scene.send("face", "third")
    assert again.status_code == 201, again.text
    assert len(scene.files.kept) == 1
    assert scene.files.kept != kept


async def test_an_aadhaar_card_only_when_allowed_and_only_covered(scene: Scene) -> None:
    async with scene.db.tenant(scene.org) as session:
        interview = await session.get_one(Interview, UUID(scene.interview))
        rule = {"mode": "photo_and_id", "documents": ["voter_id", "aadhaar"]}
        interview.policy = {**interview.policy, "identity_check": rule}
    await scene.agree()
    bare = await scene.send("document", document_type="aadhaar", covered=False)
    assert bare.status_code == 422 and bare.json()["code"] == "number-not-covered"
    assert scene.files.kept == {}
    covered = await scene.send("document", document_type="aadhaar", covered=True)
    assert covered.status_code == 201


async def test_not_a_picture(scene: Scene) -> None:
    await scene.agree()
    for image in ("not base64!", "aGVsbG8="):
        sent = await scene.desktop.interview(
            "POST", scene.interview, "identity-photos", {"kind": "face", "image": image}
        )
        assert sent.status_code == 422 and sent.json()["code"] == "invalid-photo"


async def test_someone_who_cannot_take_photos_starts_and_is_checked_by_a_person(
    scene: Scene,
) -> None:
    consent = await scene.agree()
    chosen = await scene.desktop.interview("POST", scene.interview, "identity-other-way")
    assert chosen.status_code == 200 and chosen.json()["other_way"] is True
    await scene.start(consent)
    await scene.finish()
    seen = await scene.seen()
    assert seen["state"] == "another_way" and seen["other_way_at"] and seen["refused"] == []
    by_photo = await scene.decide("same_person")
    assert by_photo.status_code == 409 and by_photo.json()["code"] == "no-photo"
    unsaid = await scene.decide("same_person", method="another_way")
    assert unsaid.status_code == 422 and unsaid.json()["code"] == "note-required"
    said = await scene.decide("same_person", "Showed their licence on a call", "another_way")
    assert said.status_code == 200 and said.json()["state"] == "compared"


async def test_refusing_is_never_a_dead_end(scene: Scene) -> None:
    await scene.agree()
    await scene.both()
    consent = await scene.agree("identity_document")
    briefing = await scene.desktop.briefing(scene.interview)
    assert briefing["identity_check"]["mode"] == "photo"
    assert briefing["identity_check"]["taken"] == ["face"]
    assert len(scene.files.kept) == 1  # the ID photo went with the refusal
    consent = await scene.agree("identity_photo", "identity_document")
    assert scene.files.kept == {}
    await scene.start(consent)
    assert (await scene.send("start")).json()["code"] == "photo-not-asked"
    await scene.finish()
    seen = await scene.seen()
    assert seen["state"] == "another_way" and seen["asked"] == "photo_and_id"
    assert seen["refused"] == ["identity_photo", "identity_document"]


async def test_a_person_compares_and_nothing_else_changes(scene: Scene) -> None:
    consent = await scene.agree()
    await scene.both()
    assert (await scene.seen())["state"] == "before"
    soon = await scene.decide("same_person")
    assert soon.status_code == 409 and soon.json()["code"] == "interview-not-started"
    await scene.start(consent)
    for kind, name in (("start", "one"), ("start", "two"), ("end", "early"), ("end", "last")):
        assert (await scene.send(kind, name)).status_code == 201
    await scene.finish()
    seen = await scene.seen()
    assert seen["state"] == "ready" and seen["decision"] is None
    assert [p["kind"] for p in seen["photos"]] == ["face", "document", "start", "end"]
    assert seen["photos"][0]["quality"] == {"brightness": 0.52, "sharpness": 140.0, "faces": 1}
    at = f"/interviews/{scene.interview}/identity-check/photos"
    shown = {}
    for photo in seen["photos"]:
        got = await scene.team("GET", f"{at}/{photo['id']}")
        assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
        assert "no-store" in got.headers["cache-control"]
        shown[photo["kind"]] = got.content
    # The first still stays; the last one is the latest.
    assert b"one" in shown["start"] and b"last" in shown["end"]

    async with scene.db.tenant(scene.org) as session:
        interview = await session.get_one(Interview, UUID(scene.interview))
        application = await session.get_one(Application, interview.application_id)
        before = (interview.status, dict(interview.policy), application.hiring_status)
    unsaid = await scene.decide("different_person")
    assert unsaid.status_code == 422 and unsaid.json()["code"] == "note-required"
    decided = await scene.decide("different_person", "The person in the interview is older")
    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert body["state"] == "compared" and body["decision"]["outcome"] == "different_person"
    assert body["decision"]["decided_by_name"]
    async with scene.db.tenant(scene.org) as session:
        interview = await session.get_one(Interview, UUID(scene.interview))
        application = await session.get_one(Application, interview.application_id)
        assert (interview.status, dict(interview.policy), application.hiring_status) == before
        audit = (await session.scalars(select(AuditLog))).all()
        views = [row for row in audit if row.action == "identity_photo.viewed"]
        assert {row.details["kind"] for row in views} == {"face", "document", "start", "end"}
        assert all(row.actor_id for row in views)
        events = (await session.scalars(select(InterviewEvent.action))).all()
        assert "identity.compared" in events
    # Looked at again, and recorded again: the newest holds.
    assert (await scene.decide("not_sure", "Asked a colleague")).status_code == 200
    assert (await scene.seen())["decision"]["outcome"] == "not_sure"
    # The candidate isn't told through the portal that somebody doubted them.
    mine = await scene.portal.get("/api/v1/portal/interviews")
    assert mine.status_code == 200 and "different_person" not in mine.text


async def test_who_may_look_and_who_may_decide(scene: Scene) -> None:
    await scene.held()
    seen = await scene.seen()
    at = f"/interviews/{scene.interview}/identity-check"
    photo = f"{at}/photos/{seen['photos'][0]['id']}"
    outside = await scene.as_role("another organisation")
    for path in (at, photo):
        assert (await outside("GET", path)).status_code == 404
    body = {"outcome": "same_person", "note": "", "method": "photos"}
    assert (await outside("POST", f"{at}/decision", body)).status_code == 404
    # A recruiter with no part in this job.
    stranger = await scene.as_role("recruiter")
    assert (await stranger("GET", photo)).status_code == 404
    assert (await stranger("POST", f"{at}/decision", body)).status_code == 404
    unknown = await scene.team("GET", f"{at}/photos/{UUID(int=7)}")
    assert unknown.status_code == 404


async def test_deleted_days_after_the_comparison(scene: Scene) -> None:
    await scene.held()
    assert len(scene.files.kept) == 5
    assert (await scene.decide("same_person")).status_code == 200
    by = datetime.fromisoformat((await scene.seen())["delete_by"])
    assert timedelta(days=6) < by - datetime.now(UTC) <= timedelta(days=7)
    assert await scene.sweep(6) == 0
    assert await scene.sweep(8) == 5
    assert scene.files.kept == {}
    seen = await scene.seen()
    assert seen["photos"] == [] and seen["photos_deleted_at"]
    assert seen["decision"]["outcome"] == "same_person"  # what a person recorded stays


async def test_deleted_when_nobody_compares_but_not_under_a_hold(scene: Scene) -> None:
    await scene.held()
    async with scene.db.tenant(scene.org) as session:
        hold = LegalHold(
            organization_id=scene.org,
            subject_type="interview",
            subject_id=UUID(scene.interview),
            reason="A dispute",
            placed_by=await session.scalar(select(Interview.created_by)),
        )
        session.add(hold)
    assert await scene.sweep(40) == 0 and len(scene.files.kept) == 5
    async with scene.db.tenant(scene.org) as session:
        row = await session.get_one(LegalHold, hold.id)
        row.released_at = datetime.now(UTC)
        row.released_by = row.placed_by
    assert await scene.sweep(29) == 0
    assert await scene.sweep(31) == 5
    assert (await scene.seen())["state"] == "expired"


async def test_taking_the_consent_back_deletes_them_at_once(scene: Scene) -> None:
    await scene.held()
    taken = await scene.withdraw("identity_document")
    assert taken.status_code == 200, taken.text
    assert len(scene.files.kept) == 4
    assert (await scene.withdraw("identity_photo")).status_code == 200
    assert scene.files.kept == {}
    async with scene.db.tenant(scene.org) as session:
        assert (await session.scalars(select(IdentityPhoto))).all() == []
        assert (await session.scalars(select(IdentityCheck))).one().photos_deleted_at
    seen = await scene.seen()
    assert seen["state"] == "another_way"
    assert set(seen["refused"]) == {"identity_photo", "identity_document"}


async def test_taking_it_back_before_the_interview(scene: Scene) -> None:
    await scene.agree()
    await scene.both()
    assert (await scene.withdraw("identity_photo")).status_code == 200
    assert scene.files.kept == {}
    await scene.start(await scene.agree("identity_photo", "identity_document"))


async def test_the_organisation_chooses(scene: Scene, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await scene.as_role("org_admin")
    at = "/organization/identity-check"
    first = (await admin("GET", at)).json()
    assert first == {"mode": "off", "accept_aadhaar": False, "can_encrypt": True}
    async with scene.db.tenant(scene.org) as session:
        assert await rule_for_new_interview(session, scene.org) == {}
    saved = await admin("PUT", at, {"mode": "photo_and_id", "accept_aadhaar": True})
    assert saved.status_code == 200, saved.text
    async with scene.db.tenant(scene.org) as session:
        rule = (await rule_for_new_interview(session, scene.org))["identity_check"]
        assert rule["mode"] == "photo_and_id" and rule["documents"][-1] == "aadhaar"
        actions = (await session.scalars(select(AuditLog.action))).all()
        assert "identity_check.settings_changed" in actions
    assert (await admin("PUT", at, {"mode": "always"})).status_code == 422
    assert (await scene.team("PUT", at, {"mode": "off"})).status_code == 403
    monkeypatch.setenv("HV_IDENTITY_PHOTOS_KEY", "")
    monkeypatch.setattr("hirevion_core.identity_check.seal.repo_env_file", lambda: None)
    assert (await admin("GET", at)).json()["can_encrypt"] is False
    refused = await admin("PUT", at, {"mode": "photo"})
    assert refused.status_code == 503 and refused.json()["code"] == "identity-key-missing"
    assert (await admin("PUT", at, {"mode": "off"})).status_code == 200
