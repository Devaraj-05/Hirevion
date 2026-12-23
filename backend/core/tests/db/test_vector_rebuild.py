"""A changed embedding model (audit Q100, ADR-0134): every stored vector names its model, two
models are never compared, and the vectors of an earlier model are made again in the background,
each old one staying until its new one is there."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import Connection, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockEmbeddings, MockLLM, fake_vector
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiRequestError, AiUnavailable, Embeddings
from hirevion_core.ai.vectors import StoredVector, keep
from hirevion_core.db.migrate import alembic_config
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.ids import uuid7
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.models import (
    Application,
    Candidate,
    Document,
    DocumentPassage,
    EmbeddingRebuild,
    Job,
    JobSkill,
    ScreeningResult,
)
from hirevion_core.screening import passages
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.evidence import PURPOSE as EVIDENCE
from hirevion_core.screening.rebuild import Target, VectorRebuild, _next, count, state
from hirevion_core.screening.runner import rerank

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
OLD, NEW = "mock-embedding", "newer-embedding"
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user: Any) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
def ai(app_db: Database) -> AiServices:
    services = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(services.llm, MockLLM)
    services.llm.scripted[EVIDENCE] = {"verdicts": []}
    return services


def embeddings(ai: AiServices) -> MockEmbeddings:
    assert isinstance(ai.embeddings, MockEmbeddings)
    return ai.embeddings


def item(value: Any) -> dict[str, Any]:
    return {"value": value, "quote": str(value), "page": 1, "section": None}


async def add_resume(session: Any, acme: Actor, job: Job, at: int, model: str = OLD) -> UUID:
    """A resume read with `model`: its own vector, its passages, the person's vector."""
    title = f"Engineer number {at}"
    profile = {
        "name": item(f"Person {at}"),
        "skills": [{"name": "Python", "years": 3, "quote": "Python"}],
        "positions": [{"title": title, "company": "Acme", "current": True, "quote": title}],
    }
    vector = StoredVector(fake_vector(title, 1536), model)
    document = Document(
        organization_id=acme.organization_id,
        kind="resume",
        job_id=job.id,
        sha256=uuid7().hex * 2,
        text=title,
        status="parsed",
        extraction=profile,
        created_by=acme.user_id,
    )
    keep(document, vector)
    session.add(document)
    await session.flush()
    person = Candidate(
        organization_id=acme.organization_id,
        name=f"Person {at}",
        profile=profile,
        resume_document_id=document.id,
    )
    keep(person, vector)
    session.add(person)
    await session.flush()
    document.candidate_id = person.id
    session.add(
        Application(
            organization_id=acme.organization_id,
            job_id=job.id,
            candidate_id=person.id,
            document_id=document.id,
            stage="parsed",
        )
    )
    cut = passages.resume_passages(profile)
    made = Embeddings([fake_vector(one.text, 1536) for one in cut], model, 1)
    await passages.save(session, acme.organization_id, cut, made, document_id=document.id)
    return document.id


async def add_job(session: Any, acme: Actor, title: str, model: str = OLD) -> Job:
    job = await jobs.create_job(
        session, acme, JobChanges(title=title, skills=[SkillInput("Python")])
    )
    keep(job, StoredVector(fake_vector(title, 1536), model))
    skills = (await session.scalars(select(JobSkill).where(JobSkill.job_id == job.id))).all()
    cut = passages.job_passages(job, skills)
    made = Embeddings([fake_vector(one.text, 1536) for one in cut], model, 1)
    await passages.save(
        session, acme.organization_id, cut, made, job_id=job.id, job_version=job.version
    )
    await session.flush()
    return job


async def a_job_with(app_db: Database, acme: Actor, people: int) -> tuple[Job, list[UUID]]:
    async with app_db.tenant(acme.organization_id) as session:
        job = await add_job(session, acme, "Backend Engineer")
        return job, [await add_resume(session, acme, job, at) for at in range(people)]


async def models(app_db: Database, acme: Actor) -> set[str]:
    """Every model that any of the organisation's vectors names."""
    async with app_db.tenant(acme.organization_id) as session:
        found: set[str] = set()
        for column in (
            Document.embedding_model,
            Candidate.embedding_model,
            Job.embedding_model,
            DocumentPassage.model,
        ):
            found |= {one for one in await session.scalars(select(column)) if one}
        return found


async def rebuilt(app_db: Database, acme: Actor, model: str = NEW) -> EmbeddingRebuild:
    async with app_db.tenant(acme.organization_id) as session:
        row = await session.scalar(select(EmbeddingRebuild).where(EmbeddingRebuild.model == model))
        assert row is not None
        return row


def worker(app_db: Database, ai: AiServices, now: Callable[[], datetime] = lambda: NOW) -> Any:
    prices = PriceBook({NEW: {"input_per_million_tokens": 1000}})
    return VectorRebuild(app_db, ai.embeddings, prices=prices, clock=now)


async def screened(app_db: Database, ai: AiServices, acme: Actor) -> list[ScreeningResult]:
    async with app_db.tenant(acme.organization_id) as session:
        ids = (await session.scalars(select(Application.id).order_by(Application.id))).all()
    out = []
    for application_id in ids:
        result = await screen_application(app_db, ai, acme.organization_id, application_id)
        assert result is not None
        out.append(result)
    return out


# What the database refuses


async def test_a_vector_cant_be_kept_without_its_model(app_db: Database, acme: Actor) -> None:
    for spoil in (
        {"embedding_model": None},
        {"embedding_model": ""},
        {"embedding_dimensions": None},
        {"embedding_dimensions": 768},
        {"embedding": None},
    ):
        with pytest.raises(IntegrityError, match="ck_jobs_embedding_model"):
            async with app_db.tenant(acme.organization_id) as session:
                job = await add_job(session, acme, "Backend Engineer")
                for name, value in spoil.items():
                    setattr(job, name, value)


async def test_one_resumes_passages_are_of_one_model(app_db: Database, acme: Actor) -> None:
    _, (document,) = await a_job_with(app_db, acme, 1)
    with pytest.raises(DBAPIError, match="two embedding models"):
        async with app_db.tenant(acme.organization_id) as session:
            await passages.save(
                session,
                acme.organization_id,
                [passages.Passage("project", 7, "Another project")],
                Embeddings([fake_vector("x", 1536)], NEW, 1),
                document_id=document,
            )
    # All of them at once is how they change.
    async with app_db.tenant(acme.organization_id) as session:
        await passages.replace(
            session,
            acme.organization_id,
            [passages.Passage("project", 7, "Another project")],
            Embeddings([fake_vector("x", 1536)], NEW, 1),
            document_id=document,
        )


async def test_a_similarity_names_the_model_it_came_from(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    await a_job_with(app_db, acme, 1)
    (result,) = await screened(app_db, ai, acme)
    assert result.semantic_similarity is not None and result.similarity_model == OLD
    with pytest.raises(IntegrityError, match="ck_screening_results_similarity_model"):
        async with app_db.tenant(acme.organization_id) as session:
            (await session.get_one(ScreeningResult, result.id)).similarity_model = None


# Nothing is compared across models


async def test_two_models_give_no_similarity_and_say_so(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    async with app_db.tenant(acme.organization_id) as session:
        job = await add_job(session, acme, "Backend Engineer")
        await add_resume(session, acme, job, 1, model=NEW)
    (result,) = await screened(app_db, ai, acme)
    assert (result.semantic_similarity, result.similarity_model) == (None, None)
    assert result.versions["similarity"] == "rebuilding"
    # Retrieval between the two finds nothing either, whoever asks for it.
    async with app_db.tenant(acme.organization_id) as session:
        other = await add_resume(session, acme, job, 2, model="a-third")
        found = await passages.retrieve(
            session, job_id=job.id, job_version=job.version, document_id=other
        )
        near = await passages.similarities(
            session, job_id=job.id, job_version=job.version, document_id=other
        )
    assert (found, near) == ({}, {})


async def test_similarities_of_two_models_dont_decide_between_people_who_tie(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor, ai: AiServices
) -> None:
    job, _ = await a_job_with(app_db, acme, 3)
    results = await screened(app_db, ai, acme)

    async def order(figures: Sequence[tuple[float, str]]) -> list[int]:
        """Each person's rank, first applicant first."""
        async with admin_engine.begin() as conn:  # a score can't be changed by the app
            for result, (value, model) in zip(results, figures, strict=True):
                await conn.execute(
                    text(
                        "UPDATE screening_results SET score = 50, semantic_similarity = :value, "
                        "similarity_model = :model WHERE id = :id"
                    ),
                    {"id": result.id, "value": value, "model": model},
                )
        async with app_db.tenant(acme.organization_id) as session:
            await rerank(session, job.id)
            ranks = await session.scalars(select(Application.rank).order_by(Application.id))
            return [int(one or 0) for one in ranks]

    assert await order([(0.1, OLD), (0.2, OLD), (0.3, OLD)]) == [3, 2, 1]
    assert await order([(0.1, OLD), (0.2, NEW), (0.3, OLD)]) == [1, 2, 3]  # who applied first


# The rebuild


async def test_a_changed_model_makes_every_vector_again(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    await a_job_with(app_db, acme, 3)
    before = await screened(app_db, ai, acme)
    async with app_db.tenant(acme.organization_id) as session:
        seen = {
            one.id: one.updated_at
            for table in (Job, Candidate)
            for one in await session.scalars(select(table))
        }
        counts = await count(session, Target(NEW, 1536))
    assert counts.stale == counts.total > 0
    embeddings(ai).model = NEW
    assert await worker(app_db, ai).run_once() is False
    assert await models(app_db, acme) == {NEW}

    row = await rebuilt(app_db, acme)
    assert (row.status, row.done, row.total, row.failed) == ("done", counts.stale, counts.stale, [])
    assert row.cost_usd == Decimal(row.input_tokens) * 1000 / 1_000_000 > 0
    assert row.estimated_usd is not None and row.estimated_usd > 0
    async with app_db.tenant(acme.organization_id) as session:
        shown = await state(session, Target(NEW, 1536))
        assert (shown["status"], shown["of_another_model"], shown["vectors"]) == (
            "current",
            0,
            counts.total,
        )
        # The jobs and the people didn't change: nothing moves to the top of a list.
        for table in (Job, Candidate):
            for one in await session.scalars(select(table)):
                assert one.updated_at == seen[one.id]
        # The similarities are worked out again, from two vectors of the new model.
        for result in before:
            again = await session.get_one(ScreeningResult, result.id)
            assert again.similarity_model == NEW and again.semantic_similarity is not None
            assert again.score == result.score
            assert again.semantic_similarity != result.semantic_similarity


async def test_it_goes_on_in_turns_and_shows_how_far_it_is(
    app_db: Database, acme: Actor, ai: AiServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hirevion_core.screening.rebuild.OWNERS_AT_ONCE", 1)
    monkeypatch.setattr("hirevion_core.screening.rebuild.BATCHES_IN_A_TURN", 2)
    _, documents = await a_job_with(app_db, acme, 3)
    embeddings(ai).model = NEW
    rebuild = worker(app_db, ai)
    assert await rebuild.turn(acme.organization_id) is True
    # The job and its passages come first; the resumes still have the vectors they had.
    async with app_db.tenant(acme.organization_id) as session:
        assert await session.scalar(select(Job.embedding_model)) == NEW
        assert set(await session.scalars(select(Document.embedding_model))) == {OLD}
        shown = await state(session, Target(NEW, 1536))
    assert shown["status"] == "rebuilding" and 0 < shown["done"] < shown["total"]
    # Deleted meanwhile: the end comes nearer, and nothing breaks.
    async with app_db.tenant(acme.organization_id) as session:
        await session.execute(
            text("DELETE FROM document_passages WHERE document_id = :d"), {"d": documents[0]}
        )
    turns = 1
    while await rebuild.turn(acme.organization_id):
        turns += 1
        assert turns < 20
    assert await models(app_db, acme) == {NEW}
    row = await rebuilt(app_db, acme)
    assert (row.status, row.done) == ("done", row.total)


async def test_an_old_vector_stays_when_the_ai_refuses_its_text(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, documents = await a_job_with(app_db, acme, 3)
    service = embeddings(ai)
    service.model = NEW

    def refuse(texts: list[str]) -> list[list[float]]:
        if any("number 1" in one for one in texts):
            raise AiRequestError("refused")
        return [fake_vector(one, 1536) for one in texts]

    service.scripted["resume.embed"] = refuse
    rebuild = worker(app_db, ai)
    await rebuild.run_once()
    async with app_db.tenant(acme.organization_id) as session:
        rows = await session.execute(select(Document.id, Document.embedding_model))
        kept = {document: model for document, model in rows}
        shown = await state(session, Target(NEW, 1536))
    assert kept == {documents[0]: NEW, documents[1]: OLD, documents[2]: NEW}
    row = await rebuilt(app_db, acme)
    assert row.status == "done" and f"document:{documents[1]}" in row.failed
    assert (shown["status"], shown["refused"]) == ("current", len(row.failed))
    # It isn't asked for again and again.
    calls = service.calls
    await worker(app_db, ai).run_once()
    assert service.calls == calls


@pytest.mark.parametrize("reason", ["budget-exceeded", "ai-unavailable"])
async def test_it_waits_for_the_budget_and_for_the_ai(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor, ai: AiServices, reason: str
) -> None:

    async def budget(dollars: int) -> None:
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO quotas (organization_id, meter, period, limit_value) "
                    "VALUES (:org, 'ai.cost.usd', 'month', :dollars) "
                    "ON CONFLICT (organization_id, meter, period) "
                    "DO UPDATE SET limit_value = :dollars"
                ),
                {"org": acme.organization_id, "dollars": dollars},
            )

    await a_job_with(app_db, acme, 2)
    service = embeddings(ai)
    service.model = NEW
    if reason == "budget-exceeded":
        await budget(0)
    else:

        def down(texts: list[str]) -> list[list[float]]:
            raise AiUnavailable("down")

        service.scripted["job.embed"] = down
    clock = [NOW]
    rebuild = worker(app_db, ai, lambda: clock[0])
    await rebuild.run_once()
    row = await rebuilt(app_db, acme)
    assert (row.status, row.reason, row.done) == ("waiting", reason, 0)
    assert await models(app_db, acme) == {OLD}  # what was there is still there
    async with app_db.tenant(acme.organization_id) as session:
        assert (await state(session, Target(NEW, 1536)))["reason"] == reason
    if reason == "budget-exceeded":
        await budget(100)
    service.scripted.pop("job.embed", None)
    await rebuild.run_once()
    assert (await rebuilt(app_db, acme)).status == "waiting"  # it rests for a while
    clock[0] += timedelta(minutes=11)
    await rebuild.run_once()
    assert (await rebuilt(app_db, acme)).status == "done"
    assert await models(app_db, acme) == {NEW}


async def test_one_worker_at_a_time_and_another_takes_over(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    await a_job_with(app_db, acme, 1)
    embeddings(ai).model = NEW
    clock = [NOW]
    first, second = (worker(app_db, ai, lambda: clock[0]) for _ in range(2))
    assert await first._start(acme.organization_id, first.target) is not None  # then it dies
    assert await second.turn(acme.organization_id) is False
    assert await models(app_db, acme) == {OLD}
    clock[0] += timedelta(minutes=6)
    await second.turn(acme.organization_id)
    assert await models(app_db, acme) == {NEW}


async def test_what_was_made_again_meanwhile_is_left_alone(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    """The recruiter edits the job while its old words are with the AI."""
    job, _ = await a_job_with(app_db, acme, 1)
    embeddings(ai).model = NEW
    rebuild = worker(app_db, ai)
    row = await rebuild._start(acme.organization_id, rebuild.target)
    async with app_db.tenant(acme.organization_id) as session:
        pieces = await _next(session, rebuild.target, "job", [])
        fresh = StoredVector(fake_vector("edited", 1536), NEW)
        keep(await session.get_one(Job, job.id), fresh)
    await rebuild._make(acme.organization_id, rebuild.target, row, pieces)
    async with app_db.tenant(acme.organization_id) as session:
        now = await session.get_one(Job, job.id)
        assert [float(x) for x in now.embedding or []] == pytest.approx(fresh.values, abs=1e-6)


async def test_nothing_happens_while_the_model_stays(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    await a_job_with(app_db, acme, 2)
    calls = embeddings(ai).calls
    assert await worker(app_db, ai).turn(acme.organization_id) is False
    assert embeddings(ai).calls == calls
    async with app_db.tenant(acme.organization_id) as session:
        assert (await session.scalars(select(EmbeddingRebuild))).all() == []
        assert (await state(session, Target(OLD, 1536)))["status"] == "current"


# The migration


def _run(connection: Connection, direction: str) -> None:
    config = alembic_config()
    config.attributes["connection"] = connection
    if direction == "down":
        command.downgrade(config, "0056")
    else:
        command.upgrade(config, "head")


async def test_the_migration_names_the_models_it_can_be_sure_of(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor, ai: AiServices
) -> None:
    job, (sure, twice, lost, copied) = await a_job_with(app_db, acme, 4)
    results = await screened(app_db, ai, acme)
    calls = [
        ("resume.embed", sure, "vendor-1"),
        ("resume.embed", twice, "vendor-1"),
        ("resume.embed", twice, "vendor-2"),  # tried again after a change: which one is kept?
        ("job.embed", job.id, "vendor-1"),
        ("job.embed", job.id, "vendor-1"),
    ]
    async with admin_engine.connect() as conn:
        outer = await conn.begin()
        try:
            for purpose, ref, model in calls:
                await conn.execute(
                    text(
                        "INSERT INTO ai_invocations (id, organization_id, occurred_at, purpose, "
                        "service, provider, model, input_refs, latency_ms, status) VALUES "
                        "(:id, :org, now(), :purpose, 'embedding', 'vendor', :model, "
                        "CAST(:refs AS jsonb), 5, 'ok')"
                    ),
                    {
                        "id": uuid7(),
                        "org": acme.organization_id,
                        "purpose": purpose,
                        "model": model,
                        "refs": json.dumps({"ref": str(ref)}),
                    },
                )
            await conn.execute(
                text(
                    "UPDATE documents SET embedding = o.embedding, "
                    "flags = jsonb_build_object('duplicate_of', CAST(:source AS text)) "
                    "FROM documents o WHERE o.id = :source AND documents.id = :copy"
                ),
                {"source": sure, "copy": copied},
            )
            await conn.run_sync(_run, "down")
            await conn.run_sync(_run, "up")
            named = dict(
                (
                    await conn.execute(
                        text("SELECT id, embedding_model FROM documents WHERE job_id = :job"),
                        {"job": job.id},
                    )
                )
                .tuples()
                .all()
            )
            assert named == {
                sure: "vendor-1",
                twice: "unknown",
                lost: "unknown",
                copied: "vendor-1",
            }
            people = dict(
                (
                    await conn.execute(
                        text(
                            "SELECT resume_document_id, embedding_model FROM candidates "
                            "WHERE organization_id = :org"
                        ),
                        {"org": acme.organization_id},
                    )
                )
                .tuples()
                .all()
            )
            assert people[sure] == "vendor-1" and people[twice] == "unknown"
            one = await conn.execute(
                text("SELECT embedding_model, embedding_dimensions FROM jobs WHERE id = :id"),
                {"id": job.id},
            )
            assert one.one() == ("vendor-1", 1536)
            figure = text("SELECT similarity_model FROM screening_results WHERE id = :id")
            assert await conn.scalar(figure, {"id": results[0].id}) == "unknown"
        finally:
            await outer.rollback()
