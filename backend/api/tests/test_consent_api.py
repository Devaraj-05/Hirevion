"""Consent per purpose over HTTP (Q149, Q165; ADR-0128): asked in the desktop app, kept word for
word, switched off when refused, and taken back in the portal with its effect carried out."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.candidate_portal import notices
from hirevion_core.candidate_portal.notices import PolicyVersion
from hirevion_core.db.session import Database
from hirevion_core.evaluation.service import evaluate_interview
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.briefing import NOTICE_VERSION
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.models import (
    AuditLog,
    CandidateRequest,
    Consent,
    Interview,
    LegalHold,
    ProctorEvidence,
    ProctorSession,
    Recording,
    RecordingSegment,
)
from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.seed import seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
PORTAL = "https://candidate.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN, candidate_origin=PORTAL)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
OPTIONAL = {"audio", "third_eye"}


class Files:
    """Storage that remembers what was deleted."""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete(self, path: Any) -> None:
        self.deleted.append(str(path))


@dataclass
class Scene:
    org: UUID
    interview: str
    desktop: DesktopClient
    portal: AsyncClient
    team: Callable[[str], Awaitable[Response]]
    db: Database
    files: Files

    async def answer(self, *refused: str) -> dict[str, Any]:
        notice = (await self.desktop.briefing(self.interview))["notice"]
        items = [
            {"purpose": item["purpose"], "accepted": item["purpose"] not in refused}
            for item in notice["items"]
        ]
        body = {"notice_version": notice["version"], "items": items}
        answered = await self.desktop.interview("POST", self.interview, "consents", body)
        assert answered.status_code == 201, answered.text
        found: dict[str, Any] = answered.json()
        return found

    async def start(self, consent: dict[str, Any]) -> None:
        briefing = await self.desktop.briefing(self.interview)
        check = await self.desktop.system_check(self.interview, briefing["mandatory_checks"])
        await self.desktop.start(self.interview, check["id"], consent["id"])

    async def policy(self) -> dict[str, Any]:
        async with self.db.tenant(self.org) as session:
            return dict((await session.get_one(Interview, UUID(self.interview))).policy)

    async def set_status(self, status: str) -> None:
        async with self.db.tenant(self.org) as session:
            (await session.get_one(Interview, UUID(self.interview))).status = status

    async def withdraw(self, *purposes: str) -> Response:
        return await self.portal.post(
            f"/api/v1/portal/consent/{self.interview}/withdraw",
            json={"purposes": list(purposes)},
            headers={"X-CSRF-Token": self.portal.cookies.get(PORTAL_CSRF_COOKIE) or ""},
        )

    async def shown(self) -> dict[str, Any]:
        (found,) = (await self.portal.get("/api/v1/portal/consent")).json()
        return dict(found)

    async def recorded(self) -> None:
        """The interview's recordings, and two still pictures kept as evidence."""
        interview = UUID(self.interview)
        async with self.db.tenant(self.org) as session:
            for track, source in (
                ("screen-1", "desktop"),
                ("camera", "desktop"),
                ("mic", "desktop"),
                ("conversation-audio-1", "egress"),
                ("third-eye-1", "egress"),
            ):
                session.add(
                    Recording(
                        organization_id=self.org,
                        interview_id=interview,
                        track=track,
                        source=source,
                        status="assembled",
                        blob_path=f"{self.org}/interviews/{interview}/{track}.mp4",
                    )
                )
            proctor = ProctorSession(
                organization_id=self.org,
                interview_id=interview,
                policy={},
                status="closed",
                level="standard",
                policy_version=1,
            )
            session.add(proctor)
            await session.flush()
            for capture in ("camera", "screen"):
                session.add(
                    ProctorEvidence(
                        organization_id=self.org,
                        proctor_session_id=proctor.id,
                        interview_id=interview,
                        kind="screenshot",
                        origin="server",
                        ref={"capture": capture, "status": "uploaded"},
                        blob_path=f"{self.org}/interviews/{interview}/evidence/{capture}.jpg",
                    )
                )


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
    async with app_db.tenant(org) as session:
        token, csrf, _ = await create_session(
            session,
            user_id=recruiter,
            organization_id=org,
            ip=None,
            user_agent=None,
            settings=IDENTITY,
            now=datetime.now(UTC),
        )
    web = client_for(api)

    async def team(path: str) -> Response:
        cookies = f"{SESSION_COOKIE}={token}; {CSRF_COOKIE}={csrf}"
        return await web.get(f"/api/v1{path}", headers={"Origin": ORIGIN, "Cookie": cookies})

    return Scene(org, str(seed.interview_id), desktop, portal, team, app_db, files)


async def test_the_notice_asks_by_purpose(scene: Scene) -> None:
    notice = (await scene.desktop.briefing(scene.interview))["notice"]
    assert notice["version"] == NOTICE_VERSION
    assert [group["key"] for group in notice["groups"]] == ["hold", "fair", "record"]
    assert all(group["title"] and group["text"] for group in notice["groups"])
    assert {i["purpose"] for i in notice["items"] if not i["required"]} == OPTIONAL
    assert "ai_evaluation" in {i["purpose"] for i in notice["items"]}
    assert any("@" in line for line in notice["rights"])  # whom to complain to
    assert any("Data Protection Board" in line for line in notice["rights"])
    assert all(p["title"] and len(p["body"]) > 200 for p in notice["policies"])
    linked = {p["key"]: p["version"] for p in notice["policies"]}
    assert linked == notices.current_versions() and len(linked) == 6
    assert notice["declined"] == []


async def test_an_optional_purpose_can_be_refused_and_is_not_collected(scene: Scene) -> None:
    consent = await scene.answer("audio", "third_eye")
    assert consent["complete"] and consent["missing"] == []
    briefing = await scene.desktop.briefing(scene.interview)
    assert briefing["third_eye"] == "off" and briefing["notice"]["declined"] == [
        "third_eye",
        "audio",
    ]
    # Asked about again: they can still change their mind.
    assert {i["purpose"] for i in briefing["notice"]["items"]} >= OPTIONAL
    phone = await scene.desktop.session_call(
        "POST", scene.interview, "/third-eye/pairings", {"interview_id": scene.interview}
    )
    assert phone.status_code == 409, phone.text

    await scene.start(consent)
    policy = await scene.policy()
    assert policy["recording"]["audio"] is False and policy["recording"]["camera"] is True
    state = await scene.desktop.state(scene.interview)
    assert state["records"] == ["screen", "camera"]  # the microphone's recorder never starts
    async with scene.db.tenant(scene.org) as session:
        row = (await session.scalars(select(Consent))).one()
        assert (row.kind, row.basis, row.channel, row.locale) == (
            "given",
            "per_purpose",
            "desktop",
            "en-IN",
        )
        assert row.policies == notices.current_versions()
        asked = {item["purpose"]: item for item in row.items}
        assert asked["audio"]["accepted"] is False and asked["audio"]["text"]
        actions = (await session.scalars(select(AuditLog.action))).all()
    assert "interview.consent.given" in actions


async def test_changing_their_mind_before_the_interview(scene: Scene) -> None:
    await scene.answer("audio", "third_eye")
    second = await scene.answer("audio")
    policy = await scene.policy()
    assert policy["third_eye"] == "optional" and policy["declined"] == ["audio"]
    assert second["complete"]


async def test_refusing_what_the_interview_needs_stops_it_without_a_dead_end(scene: Scene) -> None:
    refused = await scene.answer("transcript")
    assert not refused["complete"] and refused["missing"] == ["transcript"]
    with pytest.raises(SimulatorError, match="consents-missing"):
        await scene.start(refused)
    # A person can still be asked for something else.
    asked = await scene.desktop.interview(
        "POST", scene.interview, "accommodations", {"kinds": ["third_eye_waiver"], "note": "Please"}
    )
    assert asked.status_code == 201


async def test_an_older_answer_no_longer_holds(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await scene.answer()
    second = await scene.answer("audio")
    with pytest.raises(SimulatorError, match="consents-missing"):
        await scene.start(first)
    now = notices.policy_versions()
    changed = {**now, "recording": [PolicyVersion("2027-01-01", True, "New"), *now["recording"]]}
    with monkeypatch.context() as patched:
        patched.setattr(notices, "policy_versions", lambda: changed)
        with pytest.raises(SimulatorError, match="consents-missing"):
            await scene.start(second)
        assert (await scene.shown())["changed_policies"] == ["recording"]
    await scene.start(second)


async def test_taking_back_before_the_interview_switches_it_off(scene: Scene) -> None:
    consent = await scene.answer()
    taken = await scene.withdraw("audio")
    assert taken.status_code == 200, taken.text
    record = taken.json()
    assert record["withdrawn_at"] and record["effects"]["deleted"] is None
    assert {i["purpose"] for i in record["items"] if i["withdrawn"]} == {"audio"}
    assert (await scene.policy())["recording"]["audio"] is False
    with pytest.raises(SimulatorError, match="consents-missing"):
        await scene.start(consent)  # the app asks again
    again = await scene.withdraw("audio")
    assert again.status_code == 422 and again.json()["code"] == "not-agreed"
    await scene.start(await scene.answer("audio"))


async def test_nothing_is_pulled_away_while_the_interview_runs(scene: Scene) -> None:
    early = await scene.withdraw("audio")
    assert early.status_code == 409 and early.json()["code"] == "nothing-to-withdraw"
    await scene.start(await scene.answer())
    running = await scene.withdraw("audio")
    assert running.status_code == 409 and running.json()["code"] == "interview-running"
    assert (await scene.shown())["can_withdraw"] is False


async def test_taking_back_a_recording_deletes_it_at_once(scene: Scene) -> None:
    await scene.start(await scene.answer())
    await scene.set_status("completed")
    await scene.recorded()
    record = (await scene.withdraw("video", "audio")).json()
    assert record["effects"]["deleted"] == {
        "purposes": ["video", "audio"],
        "recordings": 3,
        "files": 3,
        "pictures": 1,
    }
    assert record["effects"]["request"] is None
    names = {path.rsplit("/", 1)[1] for path in scene.files.deleted}
    assert names == {"camera.mp4", "mic.mp4", "conversation-audio-1.mp4", "camera.jpg"}
    async with scene.db.tenant(scene.org) as session:
        left = set((await session.scalars(select(Recording.track))).all())
        assert left == {"screen-1", "third-eye-1"}
        assert (await session.scalars(select(RecordingSegment))).all() == []
    # The rest of it can't be uploaded later either.
    policy = await scene.policy()
    assert policy["recording"]["camera"] is False and policy["withdrawn"] == ["audio", "video"]
    team = (await scene.team(f"/interviews/{scene.interview}/consent")).json()
    assert {i["purpose"] for i in team["items"] if i["withdrawn"]} == {"video", "audio"}


async def test_taking_back_the_rest_asks_a_person_and_stops_the_ai(scene: Scene) -> None:
    await scene.start(await scene.answer())
    await scene.set_status("completed")
    record = (await scene.withdraw("transcript", "ai_evaluation")).json()
    assert record["effects"]["asked"] == ["transcript", "ai_evaluation"]
    assert record["effects"]["deleted"] is None
    async with scene.db.tenant(scene.org) as session:
        request = (await session.scalars(select(CandidateRequest))).one()
        assert str(request.id) == record["effects"]["request"]
        assert (request.kind, request.status) == ("consent_withdrawal", "open")
    ai = build_ai(AiSettings(profile="mock"), scene.db)
    assert await evaluate_interview(scene.db, ai.llm, scene.org, UUID(scene.interview)) is None
    async with scene.db.tenant(scene.org) as session:
        interview = await session.get_one(Interview, UUID(scene.interview))
        assert interview.status == "completed"  # nothing was scored


async def test_a_legal_hold_keeps_the_recording_and_tells_a_person(scene: Scene) -> None:
    await scene.start(await scene.answer())
    await scene.set_status("completed")
    await scene.recorded()
    async with scene.db.tenant(scene.org) as session:
        session.add(
            LegalHold(
                organization_id=scene.org,
                subject_type="interview",
                subject_id=UUID(scene.interview),
                reason="A dispute",
                placed_by=await session.scalar(select(Interview.created_by)),
            )
        )
    record = (await scene.withdraw("screen")).json()
    assert record["effects"]["not_deleted"] == "legal-hold" and record["effects"]["request"]
    assert scene.files.deleted == []


async def test_only_their_own(scene: Scene, make_organization: Any) -> None:
    other = await scene.portal.post(
        f"/api/v1/portal/consent/{UUID(int=7)}/withdraw",
        json={"purposes": ["audio"]},
        headers={"X-CSRF-Token": scene.portal.cookies.get(PORTAL_CSRF_COOKIE) or ""},
    )
    assert other.status_code == 404
    assert (await scene.team(f"/interviews/{scene.interview}/consent")).json() is None


async def test_every_version_of_a_policy_stays_readable(scene: Scene) -> None:
    now = (await scene.portal.get("/api/v1/portal/policies/recording")).json()
    assert now["current"] and [v["version"] for v in now["versions"]][-1] == "2026-10-09"
    old = (
        await scene.portal.get(
            "/api/v1/portal/policies/recording", params={"version": "2026-10-09"}
        )
    ).json()
    assert not old["current"] and old["version"] == "2026-10-09" and old["body"] != now["body"]
    missing = await scene.portal.get(
        "/api/v1/portal/policies/recording", params={"version": "2020-01-01"}
    )
    assert missing.status_code == 404
    assert (await scene.portal.get("/api/v1/portal/policies/secrets")).status_code == 422


async def test_answers_from_before_say_how_they_were_asked(
    scene: Scene, admin_engine: AsyncEngine
) -> None:
    """A row as migration 0049 leaves it: one box for everything, no versions shown."""
    await scene.answer()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE consents SET basis = 'combined', policies = '{}', "
                "notice_version = '2026-10-09', items = "
                '\'[{"purpose": "camera", "accepted": true, "required": true}]\''
            )
        )
    record = await scene.shown()
    assert record["basis"] == "combined" and record["changed_policies"] == []
    assert record["items"][0]["text"] is None
