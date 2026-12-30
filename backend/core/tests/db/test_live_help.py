"""Live help against the database (ADR-0116): the waiting interview, who is told, who may answer,
and that nothing of it reaches what the interview is judged by."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.db.session import Database
from hirevion_core.engine import phrasing
from hirevion_core.governance.dsr import export_bundle
from hirevion_core.governance.retention import sweep
from hirevion_core.interview_session import live_help
from hirevion_core.interview_session.live_help import HelpSettings
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import (
    HelpMessage,
    HelpRequest,
    Interview,
    InterviewAnswer,
    InterviewEvent,
    InterviewSession,
    TranscriptSegment,
)

from .test_conductor import (
    CANDIDATE,
    OLD_RESUME,
    SETTINGS,
    Blobs,
    MakeOrganization,
    Scene,
    invited,
    use_policy,
)
from .test_listening_conductor import AGENT, under_way

pytestmark = pytest.mark.db


async def ask(db: Database, scene: Scene, now: datetime | None = None, **says: Any) -> UUID:
    async with db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        request, _ = await live_help.ask(
            session,
            interview,
            **{"reason": "sound", "note": None, **says},
            by=CANDIDATE,
            settings=SETTINGS,
            now=now or datetime.now(UTC),
        )
        return request.id


async def mails(admin: AsyncEngine, org: UUID) -> list[dict[str, Any]]:
    async with admin.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT payload FROM outbox_events WHERE topic = 'mail' AND organization_id = :o "
                "AND payload->>'template' = 'help_requested' ORDER BY created_at"
            ),
            {"o": org},
        )
        # Links and codes wait sealed in the outbox (ADR-0123); opened as the consumer does.
        return [
            {**row.payload, "context": opened_context(load_mail_settings(), row.payload)}
            for row in rows
        ]


async def history(db: Database, scene: Scene) -> list[tuple[str, dict[str, Any]]]:
    async with db.tenant(scene.organization_id) as session:
        rows = await session.scalars(
            select(InterviewEvent)
            .where(
                InterviewEvent.interview_id == scene.interview_id,
                InterviewEvent.action.like("help.%"),
            )
            .order_by(InterviewEvent.created_at, InterviewEvent.id)
        )
        return [(row.action, row.details) for row in rows]


async def test_the_interview_waits_and_goes_on_with_all_its_time(
    app_db: Database, valkey: Redis, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    cond, scene, clock, view = await under_way(app_db, valkey, make_hiring, org)
    left, question = view.remaining_seconds, view.question
    assert await cond.wait_for_help(org, scene.interview_id, by=CANDIDATE)
    said = await cond.tick(org, scene.interview_id, by=AGENT)
    assert said is not None and said.say == phrasing.of("en").waiting_for_help
    assert said.view.voice == "paused" and said.view.silence_after is None
    assert said.view.waiting_until == clock.now() + timedelta(seconds=600)

    clock.pass_(240)
    assert await cond.tick(org, scene.interview_id, by=AGENT) is None
    # What they say to whoever helps them is kept nowhere.
    aside = await cond.answer(
        org, scene.interview_id, None, "Which cable do you mean, the black one?", by=CANDIDATE
    )
    assert not aside.say and aside.view.question == question
    async with app_db.tenant(org) as session:
        spoken = await session.scalars(
            select(TranscriptSegment.text).where(TranscriptSegment.speaker == "candidate")
        )
        assert not [line for line in spoken if "cable" in line]
        answers = await session.scalars(select(InterviewAnswer.text))
        assert not [line for line in answers if "cable" in line]

    assert await cond.carry_on(org, scene.interview_id, by=CANDIDATE)
    assert not await cond.carry_on(org, scene.interview_id, by=CANDIDATE)
    back = await cond.tick(org, scene.interview_id, by=AGENT)
    assert back is not None and back.say.startswith(phrasing.of("en").help_carry_on)
    assert question is not None and question.text in back.say
    assert back.view.remaining_seconds == left and back.view.waiting_until is None
    async with app_db.tenant(org) as session:
        row = await session.get_one(InterviewSession, scene.interview_id)
        assert row.paused_seconds == 240
        assert row.deadline_at == row.started_at + timedelta(minutes=45, seconds=240)
    assert await history(app_db, scene) == [
        ("help.paused", {"most_seconds": 600}),
        ("help.resumed", {"paused_seconds": 240, "why": "ready"}),
    ]


async def test_saying_that_they_are_ready_is_enough(
    app_db: Database, valkey: Redis, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    cond, scene, clock, _ = await under_way(app_db, valkey, make_hiring, org)
    await cond.wait_for_help(org, scene.interview_id, by=CANDIDATE)
    await cond.tick(org, scene.interview_id, by=AGENT)
    clock.pass_(60)
    result = await cond.answer(
        org, scene.interview_id, None, "Okay, I'm ready, let's continue.", by=CANDIDATE
    )
    assert result.say.startswith(phrasing.of("en").help_carry_on)
    assert result.view.waiting_until is None


async def test_a_recruiter_adds_time_and_a_dropped_connection_ends_the_wait(
    app_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_hiring: Any,
    make_organization: MakeOrganization,
) -> None:
    org = await make_organization("Acme")
    cond, scene, clock, _ = await under_way(app_db, valkey, make_hiring, org)
    await use_policy(admin_engine, scene, OLD_RESUME)
    assert await cond.wait_longer(org, scene.interview_id, by=AGENT) == 0
    await cond.wait_for_help(org, scene.interview_id, by=CANDIDATE)
    assert await cond.wait_longer(org, scene.interview_id, by=AGENT) == 300
    clock.pass_(120)
    assert await cond.interrupt(org, scene.interview_id, reason="left_room", by=AGENT)
    state = await cond.load_state(org, scene.interview_id)
    assert state is not None and state.help is None
    assert state.clock.paused_seconds == 120 and state.clock.paused_since == clock.now()
    assert [name for name, _ in await history(app_db, scene)] == [
        "help.paused",
        "help.more_time",
        "help.resumed",
    ]
    assert not await cond.wait_for_help(org, scene.interview_id, by=CANDIDATE)


async def test_the_team_is_told_once_whatever_the_candidate_clicks(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_hiring: Any,
    make_organization: MakeOrganization,
) -> None:
    org = await make_organization("Acme")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organizations SET support_email = 'help@acme.example.test' WHERE id = :o"),
            {"o": org},
        )
    scene = await invited(app_db, make_hiring, org)
    first = await ask(app_db, scene, note="I hear nothing")
    second = await ask(app_db, scene, note="Still nothing", reason="other")
    assert first == second
    async with app_db.tenant(org) as session:
        recruiter = await session.scalar(
            text("SELECT email FROM users WHERE id = :id"), {"id": scene.recruiter.user_id}
        )
        asked = (await session.scalars(select(HelpRequest))).one()
        assert (asked.reason, asked.interview_status, asked.paused) == ("sound", "invited", False)
        found = await live_help.conversation(session, asked)
        assert [m.row.text for m in found.messages] == ["I hear nothing", "Still nothing"]
        assert found.status == "waiting"
    sent = await mails(admin_engine, org)
    assert {mail["to"] for mail in sent} == {recruiter, "help@acme.example.test"}
    # What the candidate wrote stays in the app.
    assert not any("I hear nothing" in str(mail) for mail in sent)
    assert sent[0]["context"]["link"].endswith(f"/interviews?help={first}")
    assert sent[0]["context"]["when"] == "before"


async def test_an_administrator_is_told_when_the_recruiter_has_left(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_hiring: Any,
    make_user: Any,
    make_organization: MakeOrganization,
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    admin = await make_user(org, roles=["org_admin"])
    await make_user(org, roles=["interviewer"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET status = 'disabled' WHERE id = :id"),
            {"id": scene.recruiter.user_id},
        )
        address = await conn.scalar(text("SELECT email FROM users WHERE id = :id"), {"id": admin})
    await ask(app_db, scene)
    assert [mail["to"] for mail in await mails(admin_engine, org)] == [address]


async def test_a_conversation_from_the_first_word_to_the_last(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    now = datetime.now(UTC)
    request_id = await ask(app_db, scene, now, note="No sound")
    settings = HelpSettings(answer_seconds=120)
    whole = ResourceScope(scene.recruiter.user_id, organization_wide=True, team_ids=frozenset())
    actor: Actor = scene.recruiter

    async with app_db.tenant(org) as session:
        (waiting,) = await live_help.waiting_requests(session, whole, now=now)
        assert (waiting.request.id, waiting.last_from) == (request_id, "candidate")
        request, interview = await live_help.get_request(session, request_id, whole)
        assert not live_help.overdue(request, now + timedelta(seconds=119), settings)
        assert live_help.overdue(request, now + timedelta(seconds=120), settings)
        await live_help.see(session, actor, request, now=now)
        assert live_help.status_of(request) == "seen"
        await live_help.reply(session, actor, request, " Unplug it and plug it in ", now=now)
        assert live_help.status_of(request) == "answered"
        assert not live_help.overdue(request, now + timedelta(hours=1), settings)
        # Answered: it leaves everyone's pages until the candidate writes again.
        assert not await live_help.waiting_requests(session, whole, now=now)
        later = now + timedelta(seconds=5)
        await live_help.candidate_writes(session, interview, "That did it", now=later)
        assert len(await live_help.waiting_requests(session, whole, now=later)) == 1
        found = await live_help.conversation(session, request)
        assert [(m.row.sender, m.row.text) for m in found.messages] == [
            ("candidate", "No sound"),
            ("team", "Unplug it and plug it in"),
            ("candidate", "That did it"),
        ]
        assert found.messages[1].author
        await live_help.candidate_closes(session, interview, by=CANDIDATE, now=later)
        await live_help.close(session, actor, interview, request, now=later)
        assert (request.closed_by, live_help.status_of(request)) == ("candidate", "closed")
        with pytest.raises(Conflict):
            await live_help.reply(session, actor, request, "One more thing", now=later)
        with pytest.raises(Conflict):
            await live_help.candidate_writes(session, interview, "Hello?", now=later)
    assert [name for name, _ in await history(app_db, scene)] == ["help.requested", "help.closed"]
    assert await ask(app_db, scene) != request_id


async def test_only_whoever_reaches_the_interview_sees_it(
    app_db: Database,
    make_hiring: Any,
    make_user: Any,
    make_organization: MakeOrganization,
) -> None:
    org, other = await make_organization("Acme"), await make_organization("Globex")
    scene = await invited(app_db, make_hiring, org)
    request_id = await ask(app_db, scene)
    colleague = await make_user(org, roles=["recruiter"])
    own = ResourceScope(colleague, organization_wide=False, team_ids=frozenset())
    now = datetime.now(UTC)
    async with app_db.tenant(org) as session:
        assert not await live_help.waiting_requests(session, own, now=now)
        with pytest.raises(NotFound):
            await live_help.get_request(session, request_id, own)
    async with app_db.tenant(other) as session:
        outside = ResourceScope(colleague, organization_wide=True, team_ids=frozenset())
        assert not await live_help.waiting_requests(session, outside, now=now)
        with pytest.raises(NotFound):
            await live_help.get_request(session, request_id, outside)


async def test_it_is_in_the_persons_export_and_goes_when_its_time_is_up(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    now = datetime.now(UTC)
    await ask(app_db, scene, now, note="No sound")
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        bundle = await export_bundle(session, scene.recruiter, interview.candidate_id, now=now)
        assert "No sound" in str(bundle)
    async with app_db.tenant(org) as session:
        await sweep(session, org, now=now + timedelta(days=179), blobs=Blobs())  # type: ignore[arg-type]
        assert (await session.scalars(select(HelpMessage))).all()
        report = await sweep(session, org, now=now + timedelta(days=181), blobs=Blobs())  # type: ignore[arg-type]
        assert report.rows["help_messages"] == 1
        assert not (await session.scalars(select(HelpMessage))).all()
        assert not (await session.scalars(select(HelpRequest))).all()
