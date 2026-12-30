"""An interviewer that listens, against the database (ADR-0109): stopping and why it ended, silence,
the candidate's own questions, a transcript that arrives late, integrity signs for a person, and a
provider that is down."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai.types import AiUnavailable
from hirevion_core.db.session import Database
from hirevion_core.engine import phrasing
from hirevion_core.engine.silence import SilenceSettings
from hirevion_core.engine.state import InterviewState, PoolQuestion
from hirevion_core.interview_session.conductor import Conductor, Speech
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.lifecycle import By
from hirevion_core.interviews.scheduler import run_due
from hirevion_core.models import (
    CandidateQuestion,
    Interview,
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
    ProctorEvent,
    ProctorSession,
    TranscriptSegment,
)

from .test_conductor import (
    CANDIDATE,
    OLD_RESUME,
    SETTINGS,
    STRONG,
    MakeOrganization,
    Scene,
    begin,
    invited,
    prepare,
    start,
    use_policy,
)

pytestmark = pytest.mark.db

AGENT = By("agent", "test")
HELLO = "I'm a backend engineer who builds Python services and tunes PostgreSQL."


class Clock:
    """The test's own time: it moves only when the test says so."""

    def __init__(self) -> None:
        self.at = datetime.now(UTC)

    def now(self) -> datetime:
        return self.at

    def pass_(self, seconds: float) -> datetime:
        self.at += timedelta(seconds=seconds)
        return self.at


async def under_way(
    app_db: Database, valkey: Redis, make_hiring: Any, organization_id: UUID, llm: Any = None
) -> tuple[Conductor, Scene, Clock, Any]:
    """An interview with its first main question open."""
    scene = await invited(app_db, make_hiring, organization_id)
    check, consent = await prepare(app_db, scene)
    clock = Clock()
    cond = Conductor(app_db, valkey, llm=llm, media=FakeMedia(), clock=clock.now)
    await start(cond, scene, check, consent)
    view = await begin(cond, scene)
    clock.pass_(20)
    result = await say(cond, scene, view, HELLO)
    assert result.view.question is not None and result.view.question.type != "introduction"
    return cond, scene, clock, result.view


async def say(cond: Conductor, scene: Scene, view: Any, said: str, **speech: Any) -> Any:
    return await cond.answer(
        scene.organization_id,
        scene.interview_id,
        UUID(view.question.id),
        said,
        by=CANDIDATE,
        speech=Speech(**speech) if speech else None,
    )


async def more_questions(app_db: Database, scene: Scene) -> None:
    """Questions enough for the skills whatever order this interview asks them in."""
    async with app_db.tenant(scene.organization_id) as session:
        row = await session.get_one(InterviewSession, scene.interview_id)
        state = InterviewState.from_json(row.state)
        for skill in state.skills:
            state.pool += [
                PoolQuestion(
                    key=f"extra:{skill.name}:{rung}:{number}",
                    skill=skill.name,
                    difficulty=rung,
                    type="technical",
                    text=f"In {skill.name}, how would you deal with {subject}?",
                    source="library",
                    source_ref={},
                    concept=f"{skill.name} {subject}",
                )
                for rung in ("easy", "medium", "hard")
                for number, subject in enumerate((f"{rung} rollouts", f"{rung} audits"))
            ]
        row.state = state.to_json()


async def ended(app_db: Database, scene: Scene) -> tuple[str, str | None]:
    async with app_db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        return interview.status, interview.ended_reason


async def events_of(admin_engine: AsyncEngine, scene: Scene) -> dict[str, dict[str, Any]]:
    async with admin_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT action, details FROM interview_events WHERE interview_id = :id"),
            {"id": scene.interview_id},
        )
    return {action: details for action, details in rows}


async def test_stopping_is_confirmed_and_the_recruiter_sees_why_it_ended(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    cond, scene, clock, view = await under_way(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    clock.pass_(10)
    asked = await say(cond, scene, view, "Sorry, I'm not feeling well")
    assert asked.view.status == "in_progress" and asked.view.question.id == view.question.id
    clock.pass_(5)
    done = await say(cond, scene, view, "Yes, please")
    assert done.completed == "candidate_unwell" and "another time" in done.say
    assert await ended(app_db, scene) == ("completed", "candidate_unwell")
    async with app_db.tenant(scene.organization_id) as session:
        question = await session.get_one(InterviewQuestion, UUID(view.question.id))
        answers = await session.scalars(
            select(InterviewAnswer).where(InterviewAnswer.question_id == question.id)
        )
        assert question.status == "skipped" and answers.all() == []
        row = await session.get_one(InterviewSession, scene.interview_id)
        assert row.state["interrupted_question"] == view.question.id
    found = await events_of(admin_engine, scene)
    assert found["stop.requested"]["kind"] == "unwell"
    assert found["stop.confirmed"]["reason"] == "candidate_unwell"


async def test_every_way_an_interview_ends_records_its_reason(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: Any,
    make_hiring: Any,
) -> None:
    organization_id = await make_organization("Acme")
    # The app's End button.
    cond, scene, _, _ = await under_way(app_db, valkey, make_hiring, organization_id)
    await cond.complete(organization_id, scene.interview_id, "candidate_ended", by=CANDIDATE)
    assert await ended(app_db, scene) == ("completed", "candidate_ended")
    # The clock.
    cond, scene, clock, _ = await under_way(app_db, valkey, make_hiring, organization_id)
    clock.pass_(3 * 3600)
    await cond.tick(organization_id, scene.interview_id, by=AGENT)
    assert await ended(app_db, scene) == ("completed", "time_up")
    # Two drops under the one-attempt policy.
    cond, scene, _, _ = await under_way(app_db, valkey, make_hiring, organization_id)
    await cond.interrupt(organization_id, scene.interview_id, reason="left", by=By.system())
    await start(cond, scene, None, None)
    await cond.interrupt(organization_id, scene.interview_id, reason="left", by=By.system())
    assert await ended(app_db, scene) == ("completed", "left_early")
    # Gone for longer than the older, looser policy waits.
    cond, scene, _, _ = await under_way(app_db, valkey, make_hiring, organization_id)
    await use_policy(admin_engine, scene, OLD_RESUME)
    await cond.interrupt(organization_id, scene.interview_id, reason="left", by=By.system())
    await run_due(app_db, SETTINGS, now=datetime.now(UTC) + timedelta(minutes=30))
    assert await ended(app_db, scene) == ("abandoned", "abandoned")


async def test_silence_goes_step_by_step_to_a_technical_end(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    cond, scene, clock, view = await under_way(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    settings = SilenceSettings()

    async def quiet(view: Any, seconds: float) -> Any:
        clock.pass_(5)
        return await cond.silence(
            scene.organization_id, scene.interview_id, UUID(view.question.id), seconds, by=AGENT
        )

    assert await quiet(view, settings.nudge - 1) is None
    nudge = await quiet(view, settings.nudge)
    assert nudge.say == phrasing.of("en").silence_nudge
    assert nudge.view.silence_after == settings.repeat
    assert view.question.text in (await quiet(view, settings.repeat)).say
    check = await quiet(view, settings.microphone)
    assert check.view.notice["kind"] == "microphone" and check.view.notice["text"]
    moved = await quiet(view, settings.give_up)
    second = moved.view
    assert second.question.id != view.question.id and moved.completed is None
    # A late call about the first question does nothing.
    assert await quiet(view, settings.give_up) is None
    for seconds in (settings.nudge, settings.repeat, settings.microphone, settings.give_up):
        result = await quiet(second, seconds)
        assert result.completed is None
    end = await quiet(second, settings.give_up + settings.pause)
    assert end.completed == "technical"
    assert await ended(app_db, scene) == ("completed", "technical")
    found = await events_of(admin_engine, scene)
    assert found["interview.no_sound"]["questions"] == 2
    async with app_db.tenant(scene.organization_id) as session:
        first = await session.get_one(InterviewQuestion, UUID(view.question.id))
        assert first.status == "timed_out"
        row = await session.get_one(InterviewSession, scene.interview_id)
        assert row.state["answer_quality"] == []


async def test_a_question_about_the_job_is_kept_for_the_hiring_team(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    cond, scene, clock, view = await under_way(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    clock.pass_(10)
    result = await say(cond, scene, view, "Is there a joining bonus for this role?")
    assert result.view.question.id == view.question.id and "pass your question on" in result.say
    async with app_db.tenant(scene.organization_id) as session:
        [kept] = (
            await session.scalars(
                select(CandidateQuestion).where(
                    CandidateQuestion.interview_id == scene.interview_id
                )
            )
        ).all()
    assert kept.text == "Is there a joining bonus for this role?" and kept.status == "open"


async def test_a_late_transcript_joins_the_question_it_was_spoken_to(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    cond, scene, clock, view = await under_way(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    began = clock.pass_(10)
    ended_at = clock.pass_(20)
    moved = await say(cond, scene, view, STRONG, started_at=began, ended_at=ended_at, timed=True)
    second = moved.view.question
    assert second.id != view.question.id and second.asked_at is not None
    clock.pass_(2)
    tail = "and I would also keep an eye on how long callers wait"
    result = await say(
        cond,
        scene,
        moved.view,
        tail,
        started_at=ended_at - timedelta(seconds=3),
        ended_at=ended_at,
        timed=True,
    )
    assert result.say == "" and result.view.question.id == second.id
    async with app_db.tenant(scene.organization_id) as session:
        first = (
            await session.scalars(
                select(InterviewAnswer)
                .where(InterviewAnswer.question_id == UUID(view.question.id))
                .order_by(InterviewAnswer.id)
            )
        ).all()
        assert [a.text for a in first] == [STRONG, tail]
        assert first[1].flags == ["late_transcript"]
        assert (
            await session.scalar(
                select(InterviewAnswer.id).where(InterviewAnswer.question_id == UUID(second.id))
            )
        ) is None
        spoken = await session.scalar(
            select(TranscriptSegment.question_id).where(
                TranscriptSegment.interview_id == scene.interview_id,
                TranscriptSegment.text == tail,
            )
        )
        assert spoken == UUID(view.question.id)
    # A start time nobody measured is never trusted to move words to another question.
    clock.pass_(5)
    guessed = await say(cond, scene, result.view, STRONG, started_at=began)
    assert guessed.view.question.id != second.id


async def test_several_signs_together_are_shown_to_a_person_with_the_reasons(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    organization_id = await make_organization("Acme")
    cond, scene, clock, view = await under_way(app_db, valkey, make_hiring, organization_id)
    clock.pass_(5)
    async with app_db.tenant(organization_id) as session:
        watched = ProctorSession(
            organization_id=organization_id,
            interview_id=scene.interview_id,
            level="standard",
            policy_version=1,
        )
        session.add(watched)
        await session.flush()
        session.add(
            ProctorEvent(
                organization_id=organization_id,
                proctor_session_id=watched.id,
                interview_id=scene.interview_id,
                event="APPLICATION_FOCUS_CHANGE",
                source="native",
                severity="INFO",
                started_at=clock.now(),
                policy_version=1,
            )
        )
    began = clock.pass_(45)
    over = clock.pass_(30)
    fluent = (
        "The service keeps a pool of connections and each worker takes one for as long as the "
        "query runs then gives it back so that the next worker can have it and when all of them "
        "are taken the caller waits for a while and then it fails with an error that we count and "
        "alert on when it passes a limit that we chose from the load tests we ran before launch"
    )
    await say(cond, scene, view, fluent, started_at=began, ended_at=over, timed=True, pace=0.7)
    async with app_db.tenant(organization_id) as session:
        answer = await session.scalar(
            select(InterviewAnswer).where(InterviewAnswer.question_id == UUID(view.question.id))
        )
    assert answer is not None and "integrity_review" in answer.flags
    seen = {reason["signal"] for reason in answer.analysis["integrity"]["reasons"]}
    assert seen == {"silence_then_fluent", "left_window"}
    found = await events_of(admin_engine, scene)
    assert len(found["integrity.review"]["reasons"]) == 2


async def test_a_provider_that_is_down_is_left_alone_for_a_while_and_recorded(
    app_db: Database,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    class Down:
        calls = 0

        async def complete(self, *_: Any, **__: Any) -> Any:
            Down.calls += 1
            raise AiUnavailable("down")

    cond, scene, clock, view = await under_way(
        app_db, valkey, make_hiring, await make_organization("Acme"), llm=Down()
    )
    await more_questions(app_db, scene)
    for _ in range(6):
        clock.pass_(60)
        view = (await say(cond, scene, view, STRONG)).view
        assert view.question is not None and view.question.type != "final"
    assert Down.calls == 3  # then it is left alone, and nobody waits for it
    found = await events_of(admin_engine, scene)
    assert "ai.unavailable" in found
    async with app_db.tenant(scene.organization_id) as session:
        answers = (
            await session.scalars(
                select(InterviewAnswer).where(
                    InterviewAnswer.interview_id == scene.interview_id,
                    InterviewAnswer.quality.is_not(None),
                )
            )
        ).all()
    assert answers and all(a.analysis["source"] == "heuristic" for a in answers)
    assert all(a.analysis["rough"] and a.analysis["correctness"] <= 0.75 for a in answers)
