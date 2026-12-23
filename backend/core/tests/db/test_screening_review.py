"""D1 code review of screening and ranking (SP-05), ported to scoring v2 (C8-39, ADR-0097):
scoring inputs, the result cache, blind passages, the ranking and the recruiter actions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Refused
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput
from hirevion_core.models import Application, ApplicationHistory, Candidate, Document, Job
from hirevion_core.screening import config, engine, runner, workflow
from hirevion_core.screening.engine import InputsChanged, screen_application
from hirevion_core.screening.evidence import PURPOSE as EVIDENCE

from .test_interviews_schema import insert_interview

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

RESUME = (
    "Priya Nair\npriya@example.test | +91 98765 43210\n\nSummary\nPriya Nair, payments engineer\n\n"
    "Skills\nJS, Python\n\nExperience\nEngineer, Acme Payments (2020 - present)\n"
    "- Built a payments gateway\n"
)


class Recorder:
    """The evidence call's messages, with an answer that judges nothing."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def __call__(self, messages: Sequence[ChatMessage]) -> Any:
        self.sent.append(messages[-1]["content"])
        return {"verdicts": []}


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def ai(app_db: Database, recorder: Recorder) -> AiServices:
    services = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(services.llm, MockLLM)
    services.llm.scripted[EVIDENCE] = recorder
    return services


def working(*lines: str) -> list[dict[str, Any]]:
    return [
        {
            "company": "Acme Payments",
            "title": "Engineer",
            "start": "2020-01",
            "end": "2024-12",
            "quote": "Engineer, Acme Payments (2020 - present)",
            "responsibilities": [{"text": line, "quote": line} for line in lines],
        }
    ]


async def new_application(
    app_db: Database,
    actor: Actor,
    *,
    years: float | None = 6,
    sha: str = "a" * 64,
    job: Job | None = None,
    changes: JobChanges | None = None,
    skills: Sequence[str] = ("JS", "Python"),
    positions: Sequence[dict[str, Any]] | None = None,
    text_: str = RESUME,
) -> tuple[Job, Application]:
    async with app_db.tenant(actor.organization_id) as session:
        job = job or await jobs.create_job(
            session,
            actor,
            changes
            or JobChanges(
                title="Backend Engineer",
                experience_min=Decimal(4),
                responsibilities=["Build payment systems"],
                skills=[SkillInput("JavaScript"), SkillInput("Python")],
            ),
        )
        document = Document(
            organization_id=actor.organization_id,
            kind="resume",
            job_id=job.id,
            sha256=sha,
            text=text_,
            status="parsed",
            created_by=actor.user_id,
        )
        session.add(document)
        await session.flush()

        def item(value: str) -> dict[str, Any]:
            return {"value": value, "quote": value, "page": 1, "section": None}

        profile = {
            "name": item("Priya Nair"),
            "email": item(f"priya{sha[:4]}@example.test"),
            "summary": {"value": "Engineer", "quote": "Priya Nair, payments engineer"},
            "skills": [{"name": skill, "years": 4, "quote": skill} for skill in skills],
            "total_experience_years": years,
            "positions": working("Built a payments gateway") if positions is None else positions,
        }
        await profiles.build(
            session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=None
        )
        document.extraction = dict(profile)
        application = await session.scalar(
            select(Application).order_by(Application.created_at.desc()).limit(1)
        )
        assert application is not None
        return job, application


async def test_a_fresher_with_no_work_scores_zero_on_experience_not_unknown(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await new_application(app_db, acme, years=0, positions=[])
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.categories is not None
    assert result.categories["experience"] == {
        "score": 0.0,
        "weight": 25,
        "contribution": 0.0,
        "applicable": True,
    }
    assert (result.total_months, result.relevant_months) == (0, 0)
    # Knock-outs are the job's failed gates (C8-37, ADR-0095), and this job has none.
    assert result.knockouts == []


async def test_a_reset_configuration_does_not_bring_back_results_of_another_one(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, application = await new_application(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        await config.save(session, acme, job.id, blind=False)  # version 1 of the job's own
    first = await screen_application(app_db, ai, acme.organization_id, application.id)
    async with app_db.tenant(acme.organization_id) as session:
        await config.reset(session, acme, job.id)
        saved = await config.save(
            session,
            acme,
            job.id,
            weights={**config.DEFAULT_WEIGHTS, "must_have": 45, "experience": 15},
        )
        assert saved.version == 1  # the number came round again, for another configuration
    assert isinstance(ai.llm, MockLLM)
    calls = ai.llm.calls
    second = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert first is not None and second is not None
    assert second.id != first.id and ai.llm.calls == calls + 1
    # The very same configuration again is the same result.
    again = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert again is not None and again.id == second.id and ai.llm.calls == calls + 1


async def test_saving_what_the_configuration_already_says_is_not_a_new_version(
    app_db: Database, acme: Actor
) -> None:
    job, _ = await new_application(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        first = await config.save(session, acme, job.id, blind=True)
        same = await config.save(session, acme, job.id, blind=True, credits={}, thresholds={})
        assert (first.version, same.version) == (1, 1)
        nothing = await config.save(session, acme, job.id)
        assert nothing.version == 1
        changed = await config.save(session, acme, job.id, blind=False)
        assert changed.version == 2
    other, _ = await new_application(app_db, acme, sha="b" * 64)
    async with app_db.tenant(acme.organization_id) as session:
        untouched = await config.save(session, acme, other.id)
        assert untouched.inherited is True  # no override row was made for an empty save


async def test_a_built_in_configuration_cannot_be_changed_through_a_copy(
    app_db: Database, acme: Actor
) -> None:
    job, _ = await new_application(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        saved = await config.save(session, acme, job.id, blind=False)
        saved.weights["must_have"] = 1
        assert config.built_in().weights["must_have"] == config.DEFAULT_WEIGHTS["must_have"] == 35


async def test_two_applications_with_no_resume_are_each_scored_without_the_ai(
    app_db: Database, acme: Actor, ai: AiServices, recorder: Recorder
) -> None:
    job, _ = await new_application(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        ids = []
        for number in range(2):
            candidate = Candidate(
                organization_id=acme.organization_id, name=f"Empty {number}", profile={}
            )
            session.add(candidate)
            await session.flush()
            application = Application(
                organization_id=acme.organization_id,
                candidate_id=candidate.id,
                job_id=job.id,
                stage="parsed",
            )
            session.add(application)
            await session.flush()
            ids.append(application.id)
    results = [await screen_application(app_db, ai, acme.organization_id, i) for i in ids]
    assert results[0] is not None and results[1] is not None and results[0].id != results[1].id
    assert all(r is not None and (r.score, r.match_category) == (0, "review") for r in results)
    assert recorder.sent == []  # nothing to read, so nothing was sent
    assert results[0].warnings == [{"reason": "resume-unread"}]


async def test_a_resume_replaced_while_the_ai_reads_it_is_not_scored_stale(
    app_db: Database, acme: Actor, ai: AiServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, application = await new_application(app_db, acme)
    real = engine.match_application

    async def replace_the_resume_then_match(*args: Any, **kwargs: Any) -> Any:
        async with app_db.tenant(acme.organization_id) as session:
            fresh = Document(
                organization_id=acme.organization_id,
                kind="resume",
                job_id=job.id,
                sha256="c" * 64,
                text="A newer resume",
                status="parsed",
            )
            session.add(fresh)
            await session.flush()
            (await session.get_one(Application, application.id)).document_id = fresh.id
        return await real(*args, **kwargs)

    monkeypatch.setattr(engine, "match_application", replace_the_resume_then_match)
    with pytest.raises(InputsChanged):
        await screen_application(app_db, ai, acme.organization_id, application.id)
    async with app_db.tenant(acme.organization_id) as session:
        assert (await session.get_one(Application, application.id)).screening_result_id is None


async def test_evidence_for_a_skill_follows_the_aliases_the_resume_used(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await new_application(app_db, acme)
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.criteria is not None
    skills = {record["name"]: record for record in result.criteria["skills"]}
    assert (skills["JavaScript"]["match"], skills["JavaScript"]["via"]) == ("direct", "JavaScript")
    assert [o["quote"] for o in skills["JavaScript"]["evidence"]] == ["JS"]  # the resume says JS
    assert result.skill_match["matched_required"] == ["JavaScript", "Python"]


async def test_education_is_scored_from_the_eligibility_check(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    changes = JobChanges(
        title="Backend Engineer",
        skills=[SkillInput("Python")],
        requirements=[
            RequirementInput("education", "A master's degree", {"level": "master"}),
        ],
    )
    _, application = await new_application(app_db, acme, changes=changes)
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.categories is not None
    # The resume lists no education: unknown, so no credit, but not a failure either.
    assert result.categories["education"]["score"] == 0.0
    assert result.eligibility is not None and result.eligibility["status"] == "pass"


async def test_the_blind_resume_has_no_name_even_when_the_parser_found_none(
    app_db: Database, acme: Actor, ai: AiServices, recorder: Recorder
) -> None:
    _, application = await new_application(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        candidate = await session.get_one(Candidate, application.candidate_id)
        candidate.profile = {**candidate.profile, "name": None}
        document = await session.get_one(Document, application.document_id)
        document.extraction = {**(document.extraction or {}), "name": None}
    await screen_application(app_db, ai, acme.organization_id, application.id)
    assert "Priya" not in recorder.sent[0] and "Nair" not in recorder.sent[0]
    assert "Built a payments gateway" in recorder.sent[0]


@pytest.mark.parametrize(
    ("name", "filename"), [("Resume", "Resume.pdf"), ("Unnamed candidate", None)]
)
async def test_a_name_made_from_the_file_name_is_not_taken_for_the_candidate(
    app_db: Database,
    acme: Actor,
    ai: AiServices,
    recorder: Recorder,
    name: str,
    filename: str | None,
) -> None:
    """A resume with no name is filed under its file's name ("Resume"): the words of that are
    not the candidate's and the lines that use them stay."""
    line = "Built a candidate matching service and a resume parser"
    _, application = await new_application(
        app_db, acme, positions=working("Built a payments gateway", line)
    )
    async with app_db.tenant(acme.organization_id) as session:
        candidate = await session.get_one(Candidate, application.candidate_id)
        candidate.profile = {**candidate.profile, "name": None}
        candidate.name = name
        for document in (await session.scalars(select(Document))).all():
            document.filename = filename
            document.extraction = {**(document.extraction or {}), "name": None}
    await screen_application(app_db, ai, acme.organization_id, application.id)
    assert line in recorder.sent[0]


async def test_equal_scores_are_ranked_in_a_fixed_order(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, first = await new_application(app_db, acme, sha="1" * 64)
    ids = [first.id]
    for number in range(2, 5):
        _, application = await new_application(app_db, acme, sha=str(number) * 64, job=job)
        ids.append(application.id)
    async with app_db.tenant(acme.organization_id) as session:
        await session.execute(
            text("UPDATE applications SET created_at = :at WHERE job_id = :job"),
            {"at": datetime(2026, 10, 1, tzinfo=UTC), "job": job.id},
        )
    for application_id in ids:
        await runner.handle_screening_event(
            app_db,
            ai,
            acme.organization_id,
            {"action": "screen", "application_id": str(application_id)},
        )
    async with app_db.tenant(acme.organization_id) as session:
        order = [
            row.id
            for row in (
                await session.scalars(
                    select(Application)
                    .where(Application.job_id == job.id)
                    .order_by(Application.rank)
                )
            ).all()
        ]
        await runner.rerank(session, job.id)
        again = [
            row.id
            for row in (
                await session.scalars(
                    select(Application)
                    .where(Application.job_id == job.id)
                    .order_by(Application.rank)
                )
            ).all()
        ]
    assert order == sorted(ids) == again


async def test_an_application_whose_screening_gave_up_goes_to_a_person_and_does_not_block_ranking(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, good = await new_application(app_db, acme, sha="1" * 64)
    _, broken = await new_application(app_db, acme, sha="2" * 64, job=job)
    await runner.handle_screening_event(
        app_db, ai, acme.organization_id, {"action": "screen", "application_id": str(good.id)}
    )
    async with app_db.tenant(acme.organization_id) as session:
        assert (await session.get_one(Application, good.id)).stage == "screened"  # one waits
    await runner.give_up_screening(
        app_db,
        acme.organization_id,
        {"action": "screen", "application_id": str(broken.id), "job_id": str(job.id)},
    )
    async with app_db.tenant(acme.organization_id) as session:
        stored = await session.get_one(Application, broken.id)
        assert stored.stage == "review"
        history = (
            await session.scalars(
                select(ApplicationHistory).where(ApplicationHistory.application_id == broken.id)
            )
        ).all()
        assert "screening_failed" in [h.action for h in history]
        assert (await session.get_one(Application, good.id)).stage == "ranked"


# Recruiter actions


async def test_a_repeated_action_is_a_no_op_that_needs_no_reason_and_a_batch_skips_selected(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, first = await new_application(app_db, acme, sha="1" * 64)
    _, second = await new_application(app_db, acme, sha="2" * 64, job=job)
    async with app_db.tenant(acme.organization_id) as session:
        await workflow.act(
            session, acme, job.id, [first.id, second.id], "reject", reason="Not a fit"
        )
        # Sending it again without a reason changes nothing, so it asks for nothing.
        again = await workflow.act(session, acme, job.id, [first.id, second.id], "reject")
        assert [a.stage for a in again] == ["rejected", "rejected"]
        await session.execute(
            text(
                "UPDATE applications SET hiring_status='selected', stage='interviewed' WHERE id=:i"
            ),
            {"i": first.id},
        )
    async with app_db.tenant(acme.organization_id) as session:
        done = await workflow.act(
            session, acme, job.id, [first.id, second.id], "hold", reason="Wait"
        )
        stages = {a.id: a.stage for a in done}
        assert stages == {first.id: "interviewed", second.id: "on_hold"}  # the selected one stays
    async with app_db.tenant(acme.organization_id) as session:
        with pytest.raises(Conflict) as refusal:  # but when nothing could change, say so
            await workflow.act(session, acme, job.id, [first.id], "hold", reason="Wait")
        assert refusal.value.code == "application-selected"


async def test_an_application_with_a_live_interview_is_not_moved_by_a_screening_action(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    hiring = await make_hiring(org, stage="interview")
    await insert_interview(admin_engine, hiring, status="invited")
    recruiter = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    async with app_db.tenant(org) as session:
        with pytest.raises(Conflict) as refusal:
            await workflow.act(
                session, recruiter, hiring.job_id, [hiring.application_id], "reject", reason="No"
            )
        assert refusal.value.code == "interview-active"


async def test_a_decision_after_an_interview_is_reopened_only_by_someone_who_may_decide(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    hiring = scene.hiring
    async with app_db.tenant(org) as session:
        await session.execute(
            text(
                "UPDATE applications SET stage='rejected', hiring_status='rejected' WHERE id = :id"
            ),
            {"id": hiring.application_id},
        )
    only_manages = Actor(hiring.recruiter_id, org, frozenset({"candidates.manage"}))
    for action in ("shortlist", "hold", "review"):
        async with app_db.tenant(org) as session:
            with pytest.raises(Refused) as refused:
                await workflow.act(
                    session,
                    only_manages,
                    hiring.job_id,
                    [hiring.application_id],
                    action,
                    reason="Hm",
                )
            assert refused.value.code == "decision-forbidden"
    recruiter = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    async with app_db.tenant(org) as session:
        await workflow.act(
            session,
            recruiter,
            hiring.job_id,
            [hiring.application_id],
            "shortlist",
            reason="Second look",
        )
        application = await session.get_one(Application, hiring.application_id)
        assert (application.stage, application.hiring_status) == ("shortlisted", "shortlisted")


async def test_a_rejection_after_an_interview_keeps_the_score_and_rank_in_the_history(
    app_db: Database,
    make_organization: MakeOrganization,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    hiring = scene.hiring
    recruiter = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    async with app_db.tenant(org) as session:
        application = await session.get_one(Application, hiring.application_id)
        application.rank = 3
        await session.execute(
            text("UPDATE applications SET stage='interviewed' WHERE id = :id"),
            {"id": hiring.application_id},
        )
        await workflow.act(
            session, recruiter, hiring.job_id, [hiring.application_id], "reject", reason="Weak"
        )
        last = (
            await session.scalars(
                select(ApplicationHistory)
                .where(ApplicationHistory.application_id == hiring.application_id)
                .order_by(ApplicationHistory.created_at.desc())
            )
        ).first()
        assert last is not None and last.to_stage == "rejected" and last.rank == 3


async def test_a_new_order_is_written_in_one_statement(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    """ADR-0132: one update for each moved application made a job of a thousand resumes send
    hundreds of statements after every screening."""
    job, first = await new_application(app_db, acme, sha="1" * 64)
    ids = [first.id]
    for number in range(2, 8):
        _, application = await new_application(app_db, acme, sha=str(number) * 64, job=job)
        ids.append(application.id)
    for application_id in ids:
        await screen_application(app_db, ai, acme.organization_id, application_id)
    sent: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        if statement.startswith("UPDATE applications"):
            sent.append(statement)

    event.listen(app_db.engine.sync_engine, "before_cursor_execute", note)
    try:
        async with app_db.tenant(acme.organization_id) as session:
            held = await session.get_one(Application, ids[-1])
            await runner.rerank(session, job.id)
            assert sum("rank = v.rank" in statement for statement in sent) == 1
            assert not any("rank=" in statement.split("WHERE")[0] for statement in sent)
            assert held.rank is not None and held.bucket is not None  # what was loaded knows
    finally:
        event.remove(app_db.engine.sync_engine, "before_cursor_execute", note)
    async with app_db.tenant(acme.organization_id) as session:
        ranks = (
            await session.scalars(select(Application.rank).where(Application.job_id == job.id))
        ).all()
    assert sorted(rank or 0 for rank in ranks) == list(range(1, 8))
