"""The interview session over HTTP (SP-09 Tasks 4 and 6): `interview-session.md` with a DPoP
desktop, every simulator persona through a full interview on the mock AI, the recruiter's
transcript, accommodations and briefing, LiveKit's webhook, and the live events websocket.

Exit criteria: every persona finishes a full interview, and required skills are covered.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.conductor import Conductor
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import AuditLog, Interview, InterviewAnswer, InterviewSession
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.personas import PERSONAS, persona
from hirevion_interview_simulator.run import simulate
from hirevion_interview_simulator.seed import Seeded, seed_interview

pytestmark = pytest.mark.db

BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
MakeOrganization = Callable[[str], Awaitable[UUID]]


@pytest.fixture
def media() -> FakeMedia:
    return FakeMedia()


@pytest.fixture
def api(app_db: Database, valkey: Redis, media: FakeMedia) -> FastAPI:
    """The API with fake media and the mock AI (the conftest's `api`, overridden)."""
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


async def seeded(
    admin_engine: AsyncEngine,
    app_db: Database,
    make_organization: MakeOrganization,
    make_user: Any,
    *,
    coding: bool = False,
) -> tuple[Seeded, UUID]:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine,
        app_db,
        org,
        recruiter,
        password=PASSWORD,
        settings=IDENTITY,
        coding=coding,
        duration_minutes=45 if coding else 30,
    )
    return seed, recruiter


async def desktop_for(client: AsyncClient, seed: Seeded) -> DesktopClient:
    desktop = DesktopClient(client, base_url=BASE)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    return desktop


async def test_the_server_tells_the_desktop_whether_apps_may_stay_open(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C8-29 (owner, 2026-12-07): a test server lets the interview start with Docker and VS Code
    open; a production server never does."""
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    monkeypatch.delenv("HV_INTERVIEW_OPEN_APPS", raising=False)
    monkeypatch.setenv("HV_ENVIRONMENT", "development")
    assert (await desktop.briefing(interview))["open_apps"] == "allow"
    monkeypatch.setenv("HV_INTERVIEW_OPEN_APPS", "close")
    assert (await desktop.briefing(interview))["open_apps"] == "close"
    monkeypatch.setenv("HV_INTERVIEW_OPEN_APPS", "allow")
    monkeypatch.setenv("HV_ENVIRONMENT", "production")
    assert (await desktop.briefing(interview))["open_apps"] == "close"


async def test_the_contract_before_and_at_the_start_of_a_voice_interview(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    media: FakeMedia,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)

    briefing = await desktop.briefing(interview)
    assert briefing["third_eye"] == "optional" and "answer_mode" not in briefing
    assert briefing["notice"]["version"] and briefing["instructions"]
    # How long it's kept is said before the candidate agrees (C8-43): the retention defaults.
    assert briefing["kept_days"] == {"recordings": 90, "report": 365}
    assert "microphone" in briefing["mandatory_checks"]
    # The apps to close before Start: the same rules the proctor session will hold (C8-6).
    blocked = briefing["app_rules"]["blocked"]
    assert any(rule["value"] == "TeamViewer Germany GmbH" for rule in blocked)
    assert isinstance(briefing["app_rules"]["allowed"], list)
    unknown = await desktop.interview(
        "POST",
        interview,
        "system-checks",
        {"app_version": "1.4.0", "os": "W", "results": [{"check": "gpu", "status": "pass"}]},
    )
    assert unknown.status_code == 422 and unknown.json()["code"] == "unknown-check"
    outdated = await desktop.interview(
        "POST", interview, "consents", {"notice_version": "2001-01-01", "items": []}
    )
    assert outdated.status_code == 409 and outdated.json()["code"] == "notice-outdated"
    asked = await desktop.request_accommodation(interview, ["extended_time"], "dyslexia")
    assert asked["status"] == "requested"
    no_check = await desktop.interview(
        "POST",
        interview,
        "start",
        {"system_check_id": str(UUID(int=1)), "consent_id": str(UUID(int=2))},
    )
    assert no_check.status_code == 409 and no_check.json()["code"] == "checks-incomplete"

    check = await desktop.system_check(interview, briefing["mandatory_checks"])
    assert check["passed"] and check["failed_mandatory"] == []
    consent = await desktop.consent(interview, briefing["notice"])
    assert consent["complete"] and consent["missing"] == []
    started = await desktop.start(interview, check["id"], consent["id"])
    assert started["room"] == f"iv-{interview}"
    assert started["participant_identity"].startswith("candidate-")
    assert started["participant_token"] and started["livekit_url"] == media.url
    state = started["state"]
    assert state["status"] == "in_progress" and "answer_mode" not in state
    assert state["stage"] == "start" and state["voice"] == "waiting" and state["question"] is None
    assert 0 < state["remaining_seconds"] <= 30 * 60
    assert media.dispatches == [f"iv-{interview}"]
    assert (await desktop.state(interview))["status"] == "in_progress"
    # Every answer is spoken to the agent (ADR-0104): there is no way to type one.
    typed = await desktop.interview("POST", interview, "answer", {"text": "hello"})
    assert typed.status_code == 404
    other = await desktop.call(
        "GET",
        f"/interviews/{UUID(int=4)}/session",
        token=desktop.session_tokens[interview],
    )
    assert other.status_code == 403 and other.json()["code"] == "wrong-interview"
    done = await desktop.complete(interview, "candidate_ended")
    assert done == {"status": "completed"}


async def test_a_simulated_candidate_on_a_real_clock_ends_the_interview(
    interviewer_for: Any,
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    """`hv interview-sim` answers in milliseconds: the interview's 45 minutes never run out, so
    the candidate ends it, and its recordings can be put together."""
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    report = await simulate(
        desktop,
        str(seed.interview_id),
        persona("partial", seed.knowledge),
        interviewer_for(seed),
        ends_after=4,
    )
    assert report.finished and len(report.exchanges) == 4


@pytest.mark.parametrize("name", PERSONAS)
async def test_every_persona_finishes_a_full_interview(
    paced: Any,
    interviewer_for: Any,
    name: str,
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    # Someone who cheats also sends code after the coding question has closed.
    coding = name == "cheating"
    seed, recruiter = await seeded(
        admin_engine, app_db, make_organization, make_user, coding=coding
    )
    desktop = await desktop_for(client, seed)
    report = await simulate(
        desktop, str(seed.interview_id), persona(name, seed.knowledge), interviewer_for(seed)
    )
    assert report.finished, report.final_state
    assert report.final_state["voice"] == "ended" and report.final_state["question"] is None
    assert report.repeats == []  # never the same question twice (C8-10)
    kinds = [e.question_type for e in report.exchanges]
    async with app_db.tenant(seed.organization_id) as session:
        interview = await session.get_one(Interview, seed.interview_id)
    browser = await signed_in(seed.organization_id, recruiter)
    transcript = (await browser.get(f"/api/v1/interviews/{seed.interview_id}/transcript")).json()
    assert transcript["status"] == "completed" and transcript["stage"] == "evaluation"
    if name == "silent":
        # Nobody was heard: prompted, asked again, asked to check the microphone, and after two
        # questions like that it ends kindly instead of asking every question to an empty room
        # (ADR-0109).
        assert len(kinds) == 2 and interview.ended_reason == "technical"
        spoken = " ".join(s["text"] for s in transcript["segments"])
        assert "microphone" in spoken and {s["speaker"] for s in transcript["segments"]} == {"ai"}
        return
    assert interview.ended_reason == "finished"
    assert kinds[0] == "introduction" and kinds[-1] == "final"
    required = [c for c in transcript["coverage"] if c["required"]]
    assert {c["skill"] for c in required} == {"Python", "PostgreSQL"}
    assert all(c["covered"] for c in required), transcript["coverage"]
    assert {s["speaker"] for s in transcript["segments"]} == {"ai", "candidate"}
    mains = [q for q in transcript["questions"] if q["kind"] == "main"]
    assert mains and all(q["source"] in ("library", "resume", "generated", "pinned") for q in mains)
    resume = [q for q in mains if q["source"] == "resume"]
    assert resume and resume[0]["source_ref"]["field"] == "projects"

    async with app_db.tenant(seed.organization_id) as session:
        flags = {
            flag
            for answer in (
                await session.scalars(
                    select(InterviewAnswer).where(InterviewAnswer.interview_id == seed.interview_id)
                )
            ).all()
            for flag in answer.flags
        }
    if name == "adversarial":
        assert "manipulation" in flags
    if name == "cheating":
        assert {"ai_text_suspected", "repeated_answer"} <= flags
        # A person sees why, not only that something was noticed (ADR-0109).
        signs = [
            answer["integrity"]
            for question in transcript["questions"]
            for answer in question["answers"]
            if answer["integrity"]
        ]
        assert "review" in {sign["level"] for sign in signs}
        assert all(reason["detail"] for sign in signs for reason in sign["reasons"])
        assert report.refusals and all(r == "409 question-not-current" for r in report.refusals)
    if name == "strong":
        spoken = " ".join(s["text"] for s in transcript["segments"] if s["speaker"] == "ai")
        assert "five working days" in spoken  # the FAQ, and only the FAQ, answered it
    if name in ("strong", "partial"):
        assert "manipulation" not in flags


async def test_the_recruiter_sees_what_was_asked_and_why_it_ended(
    interviewer_for: Any,
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    """ADR-0109: a question nobody could answer reaches the hiring team, and an interview the
    candidate stopped says so."""
    seed, recruiter = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    iv = str(seed.interview_id)
    briefing = await desktop.briefing(iv)
    check = await desktop.system_check(iv, briefing["mandatory_checks"])
    consent = await desktop.consent(iv, briefing["notice"])
    await desktop.start(iv, check["id"], consent["id"])
    interviewer = interviewer_for(seed)
    await interviewer.begin()
    browser = await signed_in(seed.organization_id, recruiter)
    path = f"/api/v1/interviews/{seed.interview_id}/transcript"
    running = (await browser.get(path)).json()
    assert running["ended_reason"] is None and running["candidate_questions"] == []
    await interviewer.hears("Is there a joining bonus for this role?")
    await interviewer.hears("I'm not feeling well, can we stop?")
    assert (await desktop.state(iv))["status"] == "in_progress"  # asked first, never assumed
    await interviewer.hears("Yes please")
    assert (await desktop.state(iv))["voice"] == "ended"
    ended = (await browser.get(path)).json()
    assert ended["ended_reason"] == "candidate_unwell"
    [asked] = ended["candidate_questions"]
    assert asked["text"] == "Is there a joining bonus for this role?"
    assert asked["status"] == "open" and asked["answer"] is None

    one = f"/api/v1/interviews/{seed.interview_id}/candidate-questions/{asked['id']}"
    nothing_said = await browser.patch(one, json={"status": "answered", "answer": "  "})
    assert nothing_said.status_code == 422 and nothing_said.json()["code"] == "answer-required"
    said = {"status": "answered", "answer": "Yes, paid after the first month."}
    replied = await browser.patch(one, json=said)
    assert replied.status_code == 200, replied.text
    assert replied.json()["answer"] == said["answer"] and replied.json()["handled_by_name"]
    again = await browser.patch(one, json=said)
    assert again.json()["handled_at"] == replied.json()["handled_at"]  # nothing changed
    [seen] = (await browser.get(path)).json()["candidate_questions"]
    assert seen == replied.json()
    reopened = (await browser.patch(one, json={"status": "open"})).json()
    assert reopened["answer"] is None and reopened["handled_at"] is None
    closed = (await browser.patch(one, json={"status": "closed"})).json()
    assert closed["status"] == "closed" and closed["handled_at"]
    elsewhere = await browser.patch(
        f"/api/v1/interviews/{seed.interview_id}/candidate-questions/{uuid4()}",
        json={"status": "closed"},
    )
    assert elsewhere.status_code == 404
    async with app_db.tenant(seed.organization_id) as session:
        logged = await session.scalars(
            select(AuditLog.details).where(
                AuditLog.action == "interview.candidate_question_handled"
            )
        )
        moves = [(d["from"], d["to"]) for d in logged]
    assert sorted(moves) == [("answered", "open"), ("open", "answered"), ("open", "closed")]


async def test_the_recruiter_decides_accommodations_before_the_interview(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    seed, recruiter = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    asked = await desktop.request_accommodation(interview, ["relaxed_gaze", "breaks"], "RSI")
    browser = await signed_in(seed.organization_id, recruiter)
    listed = (await browser.get(f"/api/v1/interviews/{interview}/accommodations")).json()
    assert [(a["id"], a["status"]) for a in listed] == [(asked["id"], "requested")]
    path = f"/api/v1/interviews/{interview}/accommodations/{asked['id']}/decision"
    extra = await browser.post(path, json={"approved": ["extended_time"]})
    assert extra.status_code == 422 and extra.json()["code"] == "not-requested"
    decided = await browser.post(path, json={"approved": ["relaxed_gaze"], "note": "Approved"})
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved" and decided.json()["approved_kinds"] == [
        "relaxed_gaze"
    ]
    again = await browser.post(path, json={"approved": []})
    assert again.status_code == 409 and again.json()["code"] == "already-decided"
    briefing = await desktop.briefing(interview)
    assert briefing["accommodations"] == {
        "requested": ["relaxed_gaze", "breaks"],
        "approved": ["relaxed_gaze"],
    }
    gone = await desktop.interview(
        "POST", interview, "accommodations", {"kinds": ["text_answers"], "note": ""}
    )
    assert gone.status_code == 422 and gone.json()["code"] == "unknown-kind"


async def test_the_interview_briefing_is_the_organisations_to_set(
    app_db: Database, make_organization: MakeOrganization, make_user: Any, signed_in: Any
) -> None:
    org = await make_organization("Acme")
    admin = await make_user(org, roles=["org_admin"])
    browser = await signed_in(org, admin)
    assert (await browser.get("/api/v1/organization/interview-briefing")).json() == {
        "instructions": [],
        "faq": [],
    }
    body = {
        "instructions": ["  Join from a quiet room.  ", ""],
        "faq": [{"question": "Is the role remote?", "answer": "Hybrid."}],
    }
    saved = await browser.put("/api/v1/organization/interview-briefing", json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["instructions"] == ["Join from a quiet room."]
    twice = {"faq": [body["faq"][0], {"question": "is the role remote?", "answer": "No."}]}
    duplicate = await browser.put("/api/v1/organization/interview-briefing", json=twice)
    assert duplicate.status_code == 422 and duplicate.json()["code"] == "faq-duplicate"


async def test_livekits_webhook_interrupts_and_redispatches(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    media: FakeMedia,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    briefing = await desktop.briefing(interview)
    check = await desktop.system_check(interview, briefing["mandatory_checks"])
    consent = await desktop.consent(interview, briefing["notice"])
    await desktop.start(interview, check["id"], consent["id"])

    def event(kind: str) -> str:
        return json.dumps(
            {"kind": kind, "interview_id": interview, "organization_id": str(seed.organization_id)}
        )

    forged = await client.post(
        "/api/v1/livekit/webhook", content=event("candidate_left"), headers={"Authorization": "x"}
    )
    assert forged.status_code == 401 and forged.json()["code"] == "webhook-invalid"
    signed = {"Authorization": "fake-signature"}
    left = await client.post("/api/v1/livekit/webhook", content=event("agent_left"), headers=signed)
    assert left.status_code == 204 and len(media.dispatches) == 2
    # A late delivery while the candidate is (back) in the room interrupts nothing.
    identity = media.tokens[-1].identity
    media.present.add(identity)
    departure = json.dumps({**json.loads(event("candidate_left")), "identity": identity})
    late = await client.post("/api/v1/livekit/webhook", content=departure, headers=signed)
    assert late.status_code == 204
    async with app_db.tenant(seed.organization_id) as session:
        assert (await session.get_one(Interview, seed.interview_id)).status == "in_progress"
    media.present.clear()
    gone = await client.post("/api/v1/livekit/webhook", content=departure, headers=signed)
    assert gone.status_code == 204
    async with app_db.tenant(seed.organization_id) as session:
        row = await session.get_one(Interview, seed.interview_id)
    assert row.status == "interrupted" and row.interrupted_at is not None
    resumed = await desktop.start(interview, check["id"], consent["id"])
    assert resumed["state"]["status"] == "in_progress"


async def _websocket(
    app: FastAPI, path: str, headers: dict[str, str], *, messages: int
) -> tuple[list[dict[str, Any]], int | None]:
    """Opens a websocket on the app in this event loop; returns what it sent and its close code."""
    inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    await inbox.put({"type": "websocket.connect"})
    received: list[dict[str, Any]] = []
    closed: list[int] = []
    enough = asyncio.Event()

    async def receive() -> dict[str, Any]:
        return await inbox.get()

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "websocket.send":
            received.append(json.loads(message["text"]))
            if len(received) >= messages:
                enough.set()
        elif message["type"] == "websocket.close":
            closed.append(int(message.get("code", 1000)))
            enough.set()

    route, _, query = path.partition("?")
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": route,
        "raw_path": route.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        + [(b"host", b"api.hirevion.localhost")],
        "client": ("127.0.0.1", 50000),
        "server": ("api.hirevion.localhost", 80),
        "subprotocols": [],
        "state": {},
    }
    task = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(enough.wait(), 10)
    finally:
        await inbox.put({"type": "websocket.disconnect", "code": 1000})
        try:
            await asyncio.wait_for(task, 5)
        except TimeoutError:
            task.cancel()
    return received, closed[0] if closed else None


async def test_the_live_events_need_an_allowed_origin_and_a_session_that_can_see_it(
    paced: Any,
    interviewer_for: Any,
    api: FastAPI,
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    seed, recruiter = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    await simulate(
        desktop, str(seed.interview_id), persona("partial", seed.knowledge), interviewer_for(seed)
    )
    path = f"/api/v1/ws/interviews/{seed.interview_id}"
    async with app_db.tenant(seed.organization_id) as session:
        token, _, _ = await create_session(
            session,
            user_id=recruiter,
            organization_id=seed.organization_id,
            ip=None,
            user_agent=None,
            settings=IDENTITY,
            now=__import__("datetime").datetime.now(__import__("datetime").UTC),
        )
    cookie = f"{SESSION_COOKIE}={token}; {CSRF_COOKIE}=x"
    _, code = await _websocket(
        api, path, {"origin": "https://evil.example", "cookie": cookie}, messages=1
    )
    assert code == 1008
    _, code = await _websocket(api, path, {"origin": ORIGIN}, messages=1)
    assert code == 4401
    other_org = await make_organization("Globex")
    outsider = await make_user(other_org, roles=["recruiter"])
    async with app_db.tenant(other_org) as session:
        foreign, _, _ = await create_session(
            session,
            user_id=outsider,
            organization_id=other_org,
            ip=None,
            user_agent=None,
            settings=IDENTITY,
            now=__import__("datetime").datetime.now(__import__("datetime").UTC),
        )
    _, code = await _websocket(
        api, path, {"origin": ORIGIN, "cookie": f"{SESSION_COOKIE}={foreign}"}, messages=1
    )
    assert code == 4403
    events, code = await _websocket(api, path, {"origin": ORIGIN, "cookie": cookie}, messages=5)
    assert code is None and len(events) >= 5
    assert {e["type"] for e in events} <= {
        "AI_SPEAKING",
        "QUESTION_STARTED",
        "ANSWER_RECEIVED",
        "INTERVIEW_COMPLETED",
    }
    later, _ = await _websocket(
        api, f"{path}?after={events[2]['id']}", {"origin": ORIGIN, "cookie": cookie}, messages=1
    )
    assert later[0]["id"] == events[3]["id"]  # a reconnect picks up after the last one seen
    async with admin_engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM transcript_segments")) > 0


async def test_one_attempt_over_http(
    client: AsyncClient,
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    media: FakeMedia,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    """C8-9 (owner, 2026-11-22): the laptop that starts is the one that may rejoin, once and
    without redoing its checks; a taken interview refuses everything before the interview."""
    seed, _ = await seeded(admin_engine, app_db, make_organization, make_user)
    desktop = await desktop_for(client, seed)
    interview = str(seed.interview_id)
    briefing = await desktop.briefing(interview)
    check = await desktop.system_check(interview, briefing["mandatory_checks"])
    consent = await desktop.consent(interview, briefing["notice"])
    await desktop.start(interview, check["id"], consent["id"])
    async with app_db.tenant(seed.organization_id) as session:
        row = await session.get_one(InterviewSession, seed.interview_id)
    assert row.device_jkt  # the started laptop's DPoP key

    async def listed() -> dict[str, Any]:
        me = await desktop.call("GET", "/candidate-auth/me", token=desktop.access)
        assert me.status_code == 200
        [item] = me.json()["interviews"]
        return dict(item)

    running = await listed()
    assert running["attempt"] == "reconnect" and running["reconnect_until"] is None
    cond = Conductor(app_db, valkey, llm=None, media=media)
    await cond.interrupt(seed.organization_id, seed.interview_id, reason="left", by=By.system())
    dropped = await listed()
    assert dropped["attempt"] == "reconnect" and dropped["reconnect_until"]
    rejoined = await desktop.interview("POST", interview, "start", {})
    assert rejoined.status_code == 200, rejoined.text
    assert rejoined.json()["state"]["status"] == "in_progress"

    assert await desktop.complete(interview, "candidate_ended") == {"status": "completed"}
    checks = {"app_version": "1.4.0", "os": "W", "results": [{"check": "cpu", "status": "pass"}]}
    for method, action, body in (
        ("GET", "briefing", None),
        ("POST", "system-checks", checks),
        ("POST", "consents", {"notice_version": briefing["notice"]["version"], "items": []}),
        ("POST", "start", {"system_check_id": check["id"], "consent_id": consent["id"]}),
    ):
        refused = await desktop.interview(method, interview, action, body)
        assert refused.status_code == 409, (action, refused.text)
        assert refused.json()["code"] == "interview-already-taken", action

    # What is left of the recording can still be uploaded from this laptop, for a week.
    path = f"/candidate-auth/interviews/{interview}/session-token"
    granted = await desktop.call("POST", path, token=desktop.access)
    assert granted.status_code == 200, granted.text
    assert granted.json()["interview"]["status"] in ("completed", "evaluating")

    async def changed(sql: str) -> dict[str, Any]:
        async with admin_engine.begin() as conn:
            await conn.execute(text(sql), {"id": seed.interview_id})
        answer = await desktop.call("POST", path, token=desktop.access)
        assert answer.status_code == 403, answer.text
        return dict(answer.json())

    late = await changed(
        "UPDATE interviews SET completed_at = now() - interval '8 days', "
        "ended_at = now() - interval '8 days' WHERE id = :id"
    )
    assert late["code"] == "interview-not-available"
    other = await changed(
        "WITH i AS (UPDATE interviews SET completed_at = now(), ended_at = now() WHERE id = :id) "
        "UPDATE interview_sessions SET device_jkt = 'another-laptop' WHERE interview_id = :id"
    )
    assert other["code"] == "interview-not-available"
