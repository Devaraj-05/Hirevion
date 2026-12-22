"""Blind scoring against the database (ADR-0107): who may start a sheet, what settles it, and the
agreement report that only counts submitted ones."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest

from hirevion_core.access import audit
from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.db.session import Database
from hirevion_core.evaluation.calibration import own_scores, record_human_scores
from hirevion_core.evaluation.human_agreement import MIN_INTERVIEWS, agreement_report
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.service import evaluate_interview
from hirevion_core.evaluation.sheets import (
    cancel_sheet,
    list_sheets,
    open_sheets,
    own_sheet,
    start_sheet,
    submit_sheet,
    waiting_for,
)
from hirevion_core.models import Interview, InterviewReviewer

pytestmark = pytest.mark.db


async def evaluated(app_db: Database, scene: Any) -> None:
    llm, _ = offline_llm()
    await evaluate_interview(app_db, llm, scene.organization_id, scene.interview_id)


def actor(org: UUID, user: UUID) -> Actor:
    return Actor(user, org, frozenset())


async def score_all(app_db: Database, scene: Any, who: Actor, value: float) -> None:
    async with app_db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        for question in (await own_sheet(session, interview, who.user_id)).questions:
            await record_human_scores(
                session,
                who,
                interview,
                question.question_id,
                {"correctness": value, "communication": value},
            )


@pytest.fixture
def people(make_user: Any) -> Callable[[UUID], Awaitable[tuple[Actor, Actor, Actor]]]:
    async def make(org: UUID) -> tuple[Actor, Actor, Actor]:
        manager = await make_user(org, roles=["recruiter"])
        first = await make_user(org, roles=["interviewer"])
        second = await make_user(org, roles=["hiring_manager"])
        return actor(org, manager), actor(org, first), actor(org, second)

    return make


async def test_two_people_score_the_same_interview_and_it_settles(
    app_db: Database, make_organization: Any, make_completed_interview: Any, people: Any
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    await evaluated(app_db, scene)
    manager, first, second = await people(org)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        asked = await start_sheet(session, manager, interview, first.user_id)
        again = await start_sheet(session, manager, interview, first.user_id)
        assert asked.id == again.id and asked.requested_by == manager.user_id
        # They can open the interview now: they are one of its reviewers.
        assert await session.get(InterviewReviewer, (scene.interview_id, first.user_id))
        own = await start_sheet(session, second, interview)
        assert own.requested_by is None
        assert await open_sheets(session, first.user_id, [scene.interview_id]) == {
            scene.interview_id
        }
        assert await open_sheets(session, manager.user_id, [scene.interview_id]) == set()
        [(sheet, waiting, _, _)] = await waiting_for(session, first.user_id)
        assert sheet.id == asked.id and waiting.id == scene.interview_id

        sheet = await own_sheet(session, interview, first.user_id)
        # The answered questions the AI scored too, with the answers as transcribed.
        assert {q.question_id for q in sheet.questions} == {
            scene.questions[key] for key in ("postgres", "follow_up", "python")
        }
        assert all(q.answer and q.text for q in sheet.questions)
        assert next(q for q in sheet.questions if q.kind == "follow_up").parent_question
        assert len(sheet.missing) == 3
        with pytest.raises(Conflict) as unfinished:
            await submit_sheet(session, first, interview)
        assert unfinished.value.code == "scores-missing"

    await score_all(app_db, scene, first, 6.0)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        settled = await submit_sheet(session, first, interview)
        assert settled.row.submitted_at is not None and settled.missing == []
        assert await open_sheets(session, first.user_id, [scene.interview_id]) == set()
        assert [bool(row.submitted_at) for row in await list_sheets(session, interview.id)] == [
            True,
            False,
        ]
        for attempt in (
            record_human_scores(
                session, first, interview, scene.questions["python"], {"communication": 1.0}
            ),
            submit_sheet(session, first, interview),
            start_sheet(session, first, interview),
        ):
            with pytest.raises(Conflict) as settled_error:
                await attempt
            assert settled_error.value.code == "already-scored"


async def test_someone_who_opened_the_evaluation_cannot_score_blind(
    app_db: Database, make_organization: Any, make_completed_interview: Any, people: Any
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    manager, first, second = await people(org)
    async with app_db.tenant(org) as session:
        # Looking before there was an evaluation shows nothing.
        for person in (first, second):
            await audit.record(
                session,
                person,
                "report.viewed",
                "interview",
                scene.interview_id,
                details={"kind": "interview"},
            )
    await evaluated(app_db, scene)
    async with app_db.tenant(org) as session:
        await audit.record(
            session,
            first,
            "report.viewed",
            "interview",
            scene.interview_id,
            details={"kind": "evaluation"},
        )
        # The proctoring report says nothing about the answers.
        await audit.record(
            session,
            second,
            "report.viewed",
            "interview",
            scene.interview_id,
            details={"kind": "proctoring"},
        )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        with pytest.raises(Conflict) as seen:
            await start_sheet(session, manager, interview, first.user_id)
        assert seen.value.code == "already-seen"
        assert (await start_sheet(session, manager, interview, second.user_id)).id


async def test_scores_given_openly_do_not_become_blind_ones(
    app_db: Database, make_organization: Any, make_completed_interview: Any, people: Any
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    _, first, _ = await people(org)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        await record_human_scores(
            session, first, interview, scene.questions["python"], {"communication": 5.0}
        )
        with pytest.raises(Conflict) as openly:
            await start_sheet(session, first, interview)
        assert openly.value.code == "already-scored"
        assert (await agreement_report(session))["interviews"] == 0


async def test_who_can_be_asked_and_who_can_take_it_back(
    app_db: Database,
    make_organization: Any,
    make_user: Any,
    make_completed_interview: Any,
    people: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    manager, first, second = await people(org)
    stranger = await make_user(await make_organization("Globex"), roles=["interviewer"])
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        with pytest.raises(Invalid) as outside:
            await start_sheet(session, manager, interview, stranger)
        assert outside.value.code == "invalid-reviewer"
        with pytest.raises(NotFound):
            await own_sheet(session, interview, first.user_id)

        sheet = await start_sheet(session, manager, interview, first.user_id)
        await record_human_scores(
            session, first, interview, scene.questions["python"], {"communication": 5.0}
        )
        with pytest.raises(NotFound):
            await cancel_sheet(session, second, interview, sheet.id, may_manage=False)
        await cancel_sheet(session, manager, interview, sheet.id, may_manage=True)
        # Its scores go with it, so the person can start over.
        assert await own_scores(session, interview.id, first.user_id) == []
        assert (await start_sheet(session, manager, interview, first.user_id)).id != sheet.id


async def test_the_agreement_report_counts_submitted_sheets_and_waits_for_enough(
    app_db: Database, make_organization: Any, make_completed_interview: Any, people: Any
) -> None:
    org = await make_organization("Acme")
    manager, first, second = await people(org)
    scenes = [await make_completed_interview(org) for _ in range(2)]
    for scene in scenes:
        await evaluated(app_db, scene)
        async with app_db.tenant(org) as session:
            interview = await session.get_one(Interview, scene.interview_id)
            for person in (first, second):
                await start_sheet(session, manager, interview, person.user_id)
        await score_all(app_db, scene, first, 6.0)
        await score_all(app_db, scene, second, 8.0)
    async with app_db.tenant(org) as session:
        assert (await agreement_report(session))["interviews"] == 0  # nothing is submitted yet
        for scene in scenes:
            interview = await session.get_one(Interview, scene.interview_id)
            await submit_sheet(session, first, interview)
        await submit_sheet(
            session, second, await session.get_one(Interview, scenes[0].interview_id)
        )
        report = await agreement_report(session)
    assert report["minimum"]["interviews"] == MIN_INTERVIEWS
    assert (report["interviews"], report["scored_by_two"]) == (2, 1)
    assert (report["reviewers"], report["open_sheets"]) == (2, 1)
    # Three answers in each interview: one pair of people, three people beside the AI.
    assert (report["human_human"]["interviews"], report["human_human"]["answers"]) == (1, 3)
    assert (report["human_ai"]["interviews"], report["human_ai"]["answers"]) == (2, 9)
    for part in (report["human_human"], report["human_ai"]):
        assert part["enough"] is False and part["weighted_kappa"] is None
        assert set(part["by_dimension"]) == {"correctness", "communication"}
    assert report["ai_as_close_as_people"] is None


async def test_with_enough_interviews_the_report_gives_figures(
    app_db: Database,
    make_organization: Any,
    make_completed_interview: Any,
    people: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hirevion_core.evaluation import human_agreement

    monkeypatch.setattr(human_agreement, "MIN_INTERVIEWS", 1)
    monkeypatch.setattr(human_agreement, "MIN_ANSWERS", 3)
    org = await make_organization("Acme")
    manager, first, second = await people(org)
    scene = await make_completed_interview(org)
    await evaluated(app_db, scene)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        for person in (first, second):
            await start_sheet(session, manager, interview, person.user_id)
    await score_all(app_db, scene, first, 6.0)
    await score_all(app_db, scene, second, 8.0)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        await submit_sheet(session, first, interview)
        await submit_sheet(session, second, interview)
        report = await agreement_report(session)
    people_only = report["human_human"]
    assert people_only["enough"] and people_only["mean_abs_diff"] == 2.0
    assert people_only["mean_difference"] is None and people_only["within_one"] == 0.0
    ai = report["human_ai"]
    assert ai["answers"] == 6 and ai["mean_difference"] is not None
    assert -10 <= ai["mean_difference"] <= 10 and ai["mean_abs_diff"] >= 1.0
