"""Past candidates for a new job (Q102, ADR-0144): only people who agreed and whose time isn't
over, by the screening's own rules, and never written to without a recruiter."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import event, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.ai.vectors import StoredVector, keep
from hirevion_core.candidates import future_jobs, past, profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.governance import retention
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateAccount,
    Document,
    FutureJobConsent,
    Job,
    MailBlock,
    MailDelivery,
)

pytestmark = pytest.mark.db

DIMENSIONS = 1536
MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(hibp_enabled=False)
MAIL = load_mail_settings()
WORDS = past.LETTERS["added"]
ASK = past.LETTERS["invited"]


def everything(actor: Actor) -> ResourceScope:
    return ResourceScope(actor.user_id, organization_wide=True, team_ids=frozenset())


async def recruiter(organization: UUID, make_user: Any) -> Actor:
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    return await recruiter(await make_organization("Acme"), make_user)


def vector(axis: int, model: str = "mock-embedding") -> StoredVector:
    out = [0.0] * DIMENSIONS
    out[axis] = 1.0
    return StoredVector(out, model)


async def a_job(app_db: Database, actor: Actor, title: str, *skills: str) -> Job:
    async with app_db.tenant(actor.organization_id) as session:
        job = await jobs.create_job(
            session, actor, JobChanges(title=title, skills=[SkillInput(name) for name in skills])
        )
        keep(job, vector(0))
        row = await session.get_one(Job, job.id)
        row.status = "open"
        return job


async def applicant(
    app_db: Database,
    actor: Actor,
    job: Job,
    name: str,
    *skills: str,
    agreed: bool = True,
    given: datetime | None = None,
    axis: int = 0,
    account: bool = True,
) -> UUID:
    """Somebody who applied to `job` with a resume, and said yes to being kept unless told
    otherwise."""
    async with app_db.tenant(actor.organization_id) as session:
        document = Document(
            organization_id=actor.organization_id,
            kind="resume",
            job_id=job.id,
            sha256=f"{abs(hash(name)):064x}"[:64],
            filename=f"{name}.pdf",
            text="\n".join((name, "Backend engineer", "Skills", ", ".join(skills))),
            status="parsed",
            created_by=actor.user_id,
        )
        session.add(document)
        await session.flush()
        email = f"{name.split()[0].lower()}@example.test"
        profile = {
            "name": {"value": name, "quote": name},
            "email": {"value": email, "quote": email},
            "skills": [{"name": skill, "quote": skill} for skill in skills],
            "positions": [
                {
                    "title": "Backend engineer",
                    "company": "Initech",
                    "start": "2021-01",
                    "current": True,
                    "quote": "Backend engineer",
                }
            ],
        }
        await profiles.build(
            session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=vector(axis)
        )
        keep(document, vector(axis))
        document.extraction = {**profile, "dropped": 0, "sections": [], "model": "fake"}
        await session.flush()
        candidate = await session.scalar(select(Candidate).where(Candidate.name == name))
        assert candidate is not None
        person = CandidateAccount(
            organization_id=actor.organization_id,
            candidate_id=candidate.id,
            name=name,
            email=email,
            locale="en-IN",
            status="active",
        )
        if account:
            session.add(person)
            await session.flush()
        if agreed:
            await future_jobs.agree(session, person, now=given)
        return candidate.id


async def search(app_db: Database, actor: Actor, job: Job, **options: Any) -> past.Matches:
    async with app_db.tenant(actor.organization_id) as session:
        row = await session.get_one(Job, job.id)
        return await past.find(session, actor.organization_id, everything(actor), row, **options)


def names(found: past.Matches) -> list[str]:
    return [match.candidate.name for match in found.people]


async def test_more_people_cost_no_more_questions_to_the_database(
    app_db: Database, acme: Actor
) -> None:
    """Resumes read before the last INTELLIGENCE_VERSION have their skills worked out during the
    search; asking the taxonomy once per person made that the slowest part of it."""
    old = await a_job(app_db, acme, "Old job", "Python")
    new = await a_job(app_db, acme, "New job", "Python", "Kafka")
    asked: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        asked.append(statement)

    engine = app_db.engine.sync_engine
    counts = []
    for names in (["Asha Rao"], ["Ravi Kumar", "Meera Iyer", "Farah Khan", "Arjun Mehta"]):
        for name in names:
            await applicant(app_db, acme, old, name, "Python", f"Skill of {name}")
        asked.clear()
        event.listen(engine, "before_cursor_execute", note)
        found = await search(app_db, acme, new)
        event.remove(engine, "before_cursor_execute", note)
        counts.append((found.compared, len(asked)))
    assert [people for people, _ in counts] == [1, 5]
    assert counts[0][1] == counts[1][1]


async def test_only_people_who_agreed_and_are_in_time_are_found(
    app_db: Database, acme: Actor, make_organization: MakeOrganization, make_user
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    now = datetime.now(UTC)
    await applicant(app_db, acme, old, "Asha Rao", "Python", "Kubernetes")
    await applicant(app_db, acme, old, "Ravi Kumar", "Python", "Kubernetes", agreed=False)
    late = now - timedelta(days=400)
    await applicant(app_db, acme, old, "Meera Iyer", "Python", "Kubernetes", given=late)
    gone = await applicant(app_db, acme, old, "Kiran Das", "Python", "Kubernetes")
    async with app_db.tenant(acme.organization_id) as session:
        account = await session.scalar(
            select(CandidateAccount).where(CandidateAccount.candidate_id == gone)
        )
        assert account is not None and await future_jobs.take_back(session, account)
    globex = await recruiter(await make_organization("Globex"), make_user)
    theirs = await a_job(app_db, globex, "Their job", "Python")
    await applicant(app_db, globex, theirs, "Zoya Khan", "Python", "Kubernetes")

    new = await a_job(app_db, acme, "Platform engineer", "Python", "Kubernetes")
    found = await search(app_db, acme, new)
    assert names(found) == ["Asha Rao"]
    # The others aren't there as a number either.
    assert (found.total, found.compared) == (1, 1)
    # Whoever applied to this job already isn't a past candidate for it.
    assert (await search(app_db, acme, old)).total == 0


async def test_a_shorter_retention_takes_people_out_at_once(
    app_db: Database, acme: Actor, make_user
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    given = datetime.now(UTC) - timedelta(days=100)
    await applicant(app_db, acme, old, "Asha Rao", "Python", given=given)
    new = await a_job(app_db, acme, "New job", "Python")
    assert (await search(app_db, acme, new)).total == 1
    admin = Actor(
        await make_user(acme.organization_id, roles=["org_admin"]),
        acme.organization_id,
        frozenset(permissions_for(["org_admin"])),
    )
    async with app_db.tenant(acme.organization_id) as session:
        policy = await retention.get_policy(session, acme.organization_id)
        await retention.set_policy(session, admin, {**policy, "future_jobs": 90})
    assert (await search(app_db, acme, new)).total == 0


async def test_they_are_put_in_order_by_the_evidence_and_an_old_no_changes_nothing(
    app_db: Database, acme: Actor
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    both = await applicant(app_db, acme, old, "Asha Rao", "Python", "Kubernetes")
    await applicant(app_db, acme, old, "Ravi Kumar", "Python")
    await applicant(app_db, acme, old, "Meera Iyer", "Cooking")
    new = await a_job(app_db, acme, "Platform engineer", "Python", "Kubernetes")
    before = await search(app_db, acme, new)
    assert names(before)[:2] == ["Asha Rao", "Ravi Kumar"]
    best = before.people[0]
    assert {r.skill for r in best.reasons} == {"Python", "Kubernetes"}
    assert all(r.quote for r in best.reasons) and best.missing == []
    assert before.people[1].missing == ["Kubernetes"]
    assert before.people[0].score > before.people[1].score

    async with app_db.tenant(acme.organization_id) as session:
        application = await session.scalar(
            select(Application).where(Application.candidate_id == both)
        )
        assert application is not None
        application.stage, application.hiring_status = "rejected", "rejected"
    after = await search(app_db, acme, new)
    assert [(m.candidate.name, m.score) for m in after.people] == [
        (m.candidate.name, m.score) for m in before.people
    ]
    [earlier] = after.people[0].earlier  # shown as a fact
    assert (earlier.job_title, earlier.hiring_status) == ("Old job", "rejected")


async def test_earlier_applications_stay_within_the_readers_reach(
    app_db: Database, acme: Actor, make_user
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    await applicant(app_db, acme, old, "Asha Rao", "Python")
    new = await a_job(app_db, acme, "New job", "Python")
    async with app_db.tenant(acme.organization_id) as session:
        stranger = await make_user(acme.organization_id, roles=["recruiter"])
        found = await past.find(
            session,
            acme.organization_id,
            ResourceScope(stranger, organization_wide=False, team_ids=frozenset()),
            await session.get_one(Job, new.id),
        )
    assert names(found) == ["Asha Rao"] and found.people[0].earlier == []


async def test_vectors_of_another_model_are_not_compared(app_db: Database, acme: Actor) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    near = await applicant(app_db, acme, old, "Asha Rao", "Python")
    other = await applicant(app_db, acme, old, "Ravi Kumar", "Python")
    async with app_db.tenant(acme.organization_id) as session:
        keep(await session.get_one(Candidate, other), vector(0, "an-older-model"))
        keep(await session.get_one(Candidate, near), vector(0))
    new = await a_job(app_db, acme, "New job", "Python")
    seen = {m.candidate.id: m.similarity for m in (await search(app_db, acme, new)).people}
    assert seen[near] == 1.0 and seen[other] is None


async def test_adding_somebody_tells_them_in_the_same_step(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    person = await applicant(app_db, acme, old, "Asha Rao", "Python")
    new = await a_job(app_db, acme, "New job", "Python")
    async with app_db.tenant(acme.organization_id) as session:
        row = await past.add(
            session,
            acme,
            everything(acme),
            await session.get_one(Job, new.id),
            person,
            WORDS,
            settings=SETTINGS,
            mail=MAIL,
        )
        assert (row.action, row.status) == ("added", "added")
    async with app_db.tenant(acme.organization_id) as session:
        application = await session.scalar(select(Application).where(Application.job_id == new.id))
        assert application is not None
        assert (application.source, application.stage) == ("past_candidates", "parsed")
        copied = await session.get_one(Document, application.document_id)
        assert copied.job_id == new.id and "Python" in (copied.text or "")
        sent = (
            await session.scalars(select(MailDelivery).where(MailDelivery.candidate_id == person))
        ).all()
        assert len(sent) == 1
        with pytest.raises(Conflict) as twice:
            await past.add(
                session,
                acme,
                everything(acme),
                await session.get_one(Job, new.id),
                person,
                WORDS,
                settings=SETTINGS,
                mail=MAIL,
            )
        assert twice.value.code == "already-applied"
    assert (await search(app_db, acme, new)).total == 0


async def test_nobody_is_added_when_the_email_cannot_go(app_db: Database, acme: Actor) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    person = await applicant(app_db, acme, old, "Asha Rao", "Python")
    new = await a_job(app_db, acme, "New job", "Python")
    async with app_db.tenant(acme.organization_id) as session:
        session.add(
            MailBlock(
                organization_id=acme.organization_id,
                address="asha@example.test",
                reason="unsubscribed",
            )
        )
    assert (await search(app_db, acme, new)).people[0].can_email is False
    with pytest.raises(Conflict) as refused:
        async with app_db.tenant(acme.organization_id) as session:
            await past.add(
                session,
                acme,
                everything(acme),
                await session.get_one(Job, new.id),
                person,
                WORDS,
                settings=SETTINGS,
                mail=MAIL,
            )
    assert refused.value.code == "email-stopped"
    async with app_db.tenant(acme.organization_id) as session:
        count = select(func.count()).select_from(Application).where(Application.job_id == new.id)
        assert await session.scalar(count) == 0


async def invited(app_db: Database, acme: Actor, new: Job, person: UUID) -> UUID:
    async with app_db.tenant(acme.organization_id) as session:
        row = await past.invite(
            session,
            acme,
            await session.get_one(Job, new.id),
            person,
            ASK,
            settings=SETTINGS,
            mail=MAIL,
        )
        assert row.status == "waiting" and "{{" not in row.body
        assert "/future-jobs" in row.body
        return row.id


async def answer(app_db: Database, acme: Actor, person: UUID, contact: UUID, yes: bool) -> None:
    async with app_db.tenant(acme.organization_id) as session:
        account = await session.scalar(
            select(CandidateAccount).where(CandidateAccount.candidate_id == person)
        )
        assert account is not None
        await past.reply(session, account, contact, yes)


async def test_an_invitation_waits_for_their_own_yes(app_db: Database, acme: Actor) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    yes = await applicant(app_db, acme, old, "Asha Rao", "Python")
    no = await applicant(app_db, acme, old, "Ravi Kumar", "Python")
    new = await a_job(app_db, acme, "New job", "Python")
    first, second = (
        await invited(app_db, acme, new, yes),
        await invited(app_db, acme, new, no),
    )
    async with app_db.tenant(acme.organization_id) as session:
        applied = select(Application.candidate_id).where(Application.job_id == new.id)
        assert (await session.scalars(applied)).all() == []
    states = {m.candidate.id: m.contact for m in (await search(app_db, acme, new)).people}
    assert states == {yes: "waiting", no: "waiting"}
    with pytest.raises(NotFound):
        await answer(app_db, acme, no, first, True)  # another person's invitation
    await answer(app_db, acme, yes, first, True)
    await answer(app_db, acme, no, second, False)
    async with app_db.tenant(acme.organization_id) as session:
        assert (await session.scalars(applied)).all() == [yes]
        with pytest.raises(Conflict) as refused:
            await past.add(
                session,
                acme,
                everything(acme),
                await session.get_one(Job, new.id),
                no,
                WORDS,
                settings=SETTINGS,
                mail=MAIL,
            )
        assert refused.value.code == "declined"


async def test_taking_it_back_closes_what_was_open(app_db: Database, acme: Actor) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    person = await applicant(app_db, acme, old, "Asha Rao", "Python")
    new = await a_job(app_db, acme, "New job", "Python")
    contact = await invited(app_db, acme, new, person)
    async with app_db.tenant(acme.organization_id) as session:
        account = await session.scalar(
            select(CandidateAccount).where(CandidateAccount.candidate_id == person)
        )
        assert account is not None
        assert len(await past.invitations(session, account)) == 1
        await future_jobs.take_back(session, account)
        assert await past.invitations(session, account) == []
        with pytest.raises(Conflict):
            await past.reply(session, account, contact, True)
        with pytest.raises(NotFound):  # and no recruiter reaches them any more
            await past.invite(
                session,
                acme,
                await session.get_one(Job, new.id),
                person,
                ASK,
                settings=SETTINGS,
                mail=MAIL,
            )
        kept = (await session.scalars(select(FutureJobConsent))).all()
        assert len(kept) == 1 and kept[0].withdrawn_at is not None  # the record of it stays


async def test_only_an_open_job_can_write_to_people_and_an_account_is_needed_to_ask(
    app_db: Database, acme: Actor
) -> None:
    old = await a_job(app_db, acme, "Old job", "Python")
    person = await applicant(app_db, acme, old, "Asha Rao", "Python", account=False)
    new = await a_job(app_db, acme, "New job", "Python")
    [match] = (await search(app_db, acme, new)).people
    assert match.can_email is True and match.has_account is False
    with pytest.raises(Conflict) as refused:
        await invited(app_db, acme, new, person)
    assert refused.value.code == "no-account"
    async with app_db.tenant(acme.organization_id) as session:
        await session.execute(update(Job).where(Job.id == new.id).values(status="paused"))
    with pytest.raises(Conflict) as closed:
        await invited(app_db, acme, new, person)
    assert closed.value.code == "job-not-open"
