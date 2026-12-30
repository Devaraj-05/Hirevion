"""Past candidates for a new job (audit Q102; ADR-0144).

**Who is searched:** people of this organisation who agreed to be kept for future jobs
(`future_jobs.eligible`), have a resume, and aren't in the job already. Nobody else is counted,
hinted at or mentioned. The search reaches the whole organisation, because that is what they
agreed to; a reader's own reach still decides which of their earlier applications are shown.

**How:** the database takes those with the most of the job's skills, then the closest by the stored
vectors of the job's own model (ADR-0134), and `SHORTLIST` of them are compared with the job by the
screening's rules: the same evidence index, eligibility, credits, weights and thresholds. So 70
means here what it means in the ranking. No AI is called: what only the AI reads (whether a
responsibility is shown) is left out and its weight shared among the rest, as the screening does
with anything it can't judge, and the answer says so. Adding somebody to the job screens them in
full.

**What an old decision does:** nothing. It is shown as a fact and is no part of the match.

**Contact:** only when a recruiter sends the email they read. An invitation waits for the
candidate's own yes; adding somebody writes to them in the same step."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import reduce
from operator import add as plus
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import (
    Float,
    Integer,
    Text,
    and_,
    case,
    column,
    exists,
    func,
    literal,
    select,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.access.scope import ResourceScope, job_scope_clause
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.branding import brand
from hirevion_core.candidates import search
from hirevion_core.candidates.future_jobs import CONSENT_KIND, eligible, standing
from hirevion_core.candidates.profiles import one_at_a_time
from hirevion_core.candidates.resumes import resume_intelligences, resume_profile
from hirevion_core.governance.retention import get_policy
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.mail.sender import queue_mail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages import service as messages
from hirevion_core.messages import stopping
from hirevion_core.messages.fields import check, fill, first_name
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateAccount,
    CandidateSkill,
    Document,
    DocumentPassage,
    FutureJobConsent,
    Interview,
    Job,
    JobRequirement,
    JobSkill,
    MailBlock,
    MailDelivery,
    Organization,
    PastCandidateContact,
    User,
)
from hirevion_core.screening import config, eligibility, passages, scoring
from hirevion_core.screening.engine import criteria_of, facts_of
from hirevion_core.screening.matching import (
    criterion_of,
    experience_relevance,
    match_skills,
    relations_of,
    spellings,
)
from hirevion_core.webhooks.events import announce, application_data

SOURCE = "past_candidates"
SHORTLIST = 200
"""How many are compared by the rules, after the database's own choice."""
BY_SKILLS = 1000
"""How many of those with the most skills are put in order by their vectors."""
QUOTES = 5
OPEN_FOR = ("open",)
_audit = AuditService()

Contact = Literal["waiting", "accepted", "declined", "added"]


@dataclass(frozen=True, slots=True)
class Reason:
    """One of the job's skills as this person's resume shows it."""

    skill: str
    required: bool
    status: str
    level: str | None
    months: int
    quote: str | None


@dataclass(frozen=True, slots=True)
class Earlier:
    """An application of theirs that the reader may see."""

    application_id: UUID
    job_id: UUID
    job_number: int
    job_title: str
    hiring_status: str
    applied_at: datetime


@dataclass(frozen=True, slots=True)
class Match:
    candidate: Candidate
    score: int
    match_category: str
    judged: float | None
    """The share of what the job asks for that the rules could judge."""
    eligibility: str
    gates: list[str]
    """The must-haves their resume doesn't meet."""
    reasons: list[Reason]
    missing: list[str]
    relevant_months: int | None
    similarity: float | None
    last_contact: datetime | None
    kept_until: datetime
    earlier: list[Earlier] = field(default_factory=list)
    contact: Contact | None = None
    can_email: bool = True
    has_account: bool = False


@dataclass(frozen=True, slots=True)
class Matches:
    people: list[Match]
    total: int
    """How many people could be found: those who agreed and aren't in this job."""
    compared: int


async def _pool(session: AsyncSession, organization_id: UUID, job: Job, now: datetime) -> Any:
    days = (await get_policy(session, organization_id))[CONSENT_KIND]
    applied = exists(
        select(Application.id).where(
            Application.candidate_id == Candidate.id, Application.job_id == job.id
        )
    )
    return (
        select(
            Candidate.id.label("id"),
            Candidate.updated_at.label("updated_at"),
            FutureJobConsent.keep_until.label("keep_until"),
        )
        .join(FutureJobConsent, FutureJobConsent.candidate_id == Candidate.id)
        .where(eligible(now, days), Candidate.resume_document_id.is_not(None), ~applied)
    )


async def _closest(
    session: AsyncSession, pool: Any, job: Job, skills: Sequence[JobSkill]
) -> list[tuple[UUID, datetime, float | None]]:
    """The people worth comparing: by the weight of the skills they have, then by the vectors."""
    names, weights = [], []
    for at, skill in enumerate(skills):
        weight = skill.weight * (3 if skill.importance == "required" else 1)
        every = {skill.name.lower(), *spellings(skill.name)}
        for name in skill.alternatives or ():
            every |= {name.lower(), *spellings(name)}
        weights.append(weight)
        names += [(at, spelling) for spelling in sorted(every)]
    people = pool.cte("pool")
    order: list[Any] = []
    if names:
        wanted = values(column("at", Integer), column("name", Text), name="wanted").data(names)
        # Each skill once, however many of its spellings a resume holds. Counted in one step: after
        # two, PostgreSQL no longer knows how many people there are and joins them one by one.
        each = [
            func.max(case((wanted.c.at == at, weight), else_=0))
            for at, weight in enumerate(weights)
        ]
        points = (
            select(CandidateSkill.candidate_id, reduce(plus, each).label("points"))
            .join(wanted, func.lower(CandidateSkill.name) == wanted.c.name)
            .group_by(CandidateSkill.candidate_id)
            .subquery()
        )
        best = (
            select(people.c.id, people.c.keep_until, points.c.points)
            .join(points, points.c.candidate_id == people.c.id)
            .order_by(points.c.points.desc(), people.c.updated_at.desc(), people.c.id)
            .limit(BY_SKILLS)
            .cte("best")
        )
        order.append(best.c.points.desc())
    else:
        best = (
            select(people.c.id, people.c.keep_until)
            .order_by(people.c.updated_at.desc(), people.c.id)
            .limit(BY_SKILLS)
            .cte("best")
        )
    similarity: Any = literal(None, Float)
    statement = select(best.c.id, best.c.keep_until).select_from(best)
    if job.embedding is not None:
        same = and_(
            Candidate.id == best.c.id,
            Candidate.embedding_model == job.embedding_model,
            Candidate.embedding_dimensions == job.embedding_dimensions,
        )
        statement = statement.outerjoin(Candidate, same)
        similarity = 1 - Candidate.embedding.cosine_distance(list(job.embedding))
    rows = await session.execute(
        statement.add_columns(similarity.label("similarity"))
        .order_by(*order, similarity.desc().nulls_last(), best.c.id)
        .limit(SHORTLIST)
    )
    return [
        (row.id, row.keep_until, None if row.similarity is None else round(row.similarity, 4))
        for row in rows
    ]


async def _titles(
    session: AsyncSession, job: Job, documents: Sequence[UUID]
) -> dict[UUID, dict[int, float]]:
    """`passages.similarities` for many resumes at once: each past job beside the job's title."""
    query, found = aliased(DocumentPassage), aliased(DocumentPassage)
    rows = await session.execute(
        select(
            found.document_id, found.ordinal, 1 - found.embedding.cosine_distance(query.embedding)
        )
        .select_from(query)
        .join(
            found,
            and_(
                found.document_id.in_(documents),
                found.model == query.model,
                found.dimensions == query.dimensions,
            ),
        )
        .where(
            query.job_id == job.id,
            query.job_version == job.version,
            query.kind == "title",
            found.kind == "position",
        )
    )
    out: dict[UUID, dict[int, float]] = defaultdict(dict)
    for document_id, ordinal, similarity in rows:
        out[document_id][int(ordinal)] = round(float(similarity), 4)
    return out


def _judged(records: Sequence[Mapping[str, Any]], job: Job, projects: bool) -> float | None:
    """The share of the must-haves, responsibilities and projects the rules could judge: the
    ranking's `evidence_coverage`, with what only the AI reads counted as not judged."""
    required = [r for r in records if r["importance"] == "required"]
    told = [r for r in required if r["status"] in ("match", "partial", "no_match")]
    duties = sum(1 for text in job.responsibilities or [] if text.strip())
    every = len(required) + duties + bool(job.domain or job.industry) + projects
    return round(len(told) / every, 4) if every else None


def _reasons(records: Sequence[Mapping[str, Any]]) -> list[Reason]:
    shown = [r for r in records if r["status"] in ("match", "partial")]
    shown.sort(
        key=lambda r: (r["importance"] != "required", r["status"] != "match", -int(r["months"]))
    )
    out = []
    for item in shown[:QUOTES]:
        said = next((o.get("quote") for o in item["evidence"] if o.get("quote")), None)
        out.append(
            Reason(
                str(item["name"]),
                item["importance"] == "required",
                str(item["status"]),
                item["level"],
                int(item["months"]),
                str(said) if said else None,
            )
        )
    return out


async def find(
    session: AsyncSession,
    organization_id: UUID,
    scope: ResourceScope,
    job: Job,
    *,
    limit: int = 50,
    now: datetime | None = None,
) -> Matches:
    """The past candidates who fit `job` best, best first."""
    moment = now or datetime.now(UTC)
    skills = (
        await session.scalars(
            select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
        )
    ).all()
    requirements = (
        await session.scalars(
            select(JobRequirement)
            .where(JobRequirement.job_id == job.id)
            .order_by(JobRequirement.position)
        )
    ).all()
    pool = await _pool(session, organization_id, job, moment)
    total = await session.scalar(select(func.count()).select_from(pool.subquery())) or 0
    chosen = await _closest(session, pool, job, skills)
    if not chosen:
        return Matches([], total, 0)
    settings = await config.effective(session, job.id)
    criteria = criteria_of(job, skills, requirements, gate_policy=settings.policies["gate_skills"])
    wanted = [criterion_of(skill) for skill in skills]
    relations = await relations_of(session, skills)
    people = {
        row[0].id: (row[0], row[1])
        for row in await session.execute(
            select(Candidate, Document)
            .join(Document, Document.id == Candidate.resume_document_id)
            .where(Candidate.id.in_([row[0] for row in chosen]))
            # The database has compared the vectors; reading hundreds of them takes longer.
            .options(defer(Candidate.embedding), defer(Document.embedding))
        )
    }
    documents = [document for _, document in people.values()]
    titles = await _titles(session, job, [document.id for document in documents])
    read = await resume_intelligences(session, documents)
    minimum = None if job.experience_min is None else float(job.experience_min)
    found: list[Match] = []
    for candidate_id, keep_until, similarity in chosen:
        if candidate_id not in people:
            continue
        candidate, document = people[candidate_id]
        profile = resume_profile(document)
        known = read.get(document.id)
        if profile is None or known is None:
            continue  # their resume was never read: there is nothing to compare
        records = match_skills(wanted, known.get("skills") or [], relations)
        relevance = experience_relevance(
            known,
            records,
            [],
            titles.get(document.id, {}),
            titles={
                at: str(position.get("title") or "")
                for at, position in enumerate(profile.get("positions") or [])
                if isinstance(position, Mapping)
            },
            seniority=job.seniority,
        )
        assessed = eligibility.assess(
            criteria, await facts_of(session, candidate, document, known=known)
        )
        scored = scoring.score(
            {
                "as_of": known.get("as_of"),
                "skills": records,
                "criteria": [],
                "experience": relevance,
                "warnings": [],
            },
            assessed,
            experience_min=minimum,
            settings=settings,
        )
        found.append(
            Match(
                candidate=candidate,
                score=scored["score"],
                match_category=scored["match_category"],
                judged=_judged(records, job, bool(profile.get("projects"))),
                eligibility=str(assessed["status"]),
                gates=eligibility.knockouts(assessed),
                reasons=_reasons(records),
                missing=[
                    str(r["name"])
                    for r in records
                    if r["importance"] == "required" and r["status"] == "no_match"
                ],
                relevant_months=relevance.get("relevant_months"),
                similarity=similarity,
                last_contact=None,
                kept_until=keep_until,
            )
        )
    order = {"pass": 0, "needs_review": 1, "fail": 2}
    found.sort(key=lambda m: (order.get(m.eligibility, 1), -m.score, -(m.similarity or 0)))
    return Matches(await _with_history(session, scope, job, found[:limit]), total, len(found))


async def _with_history(
    session: AsyncSession, scope: ResourceScope, job: Job, found: Sequence[Match]
) -> list[Match]:
    """Their last contact, what they applied for before, and what was sent about this job."""
    ids = [match.candidate.id for match in found]
    if not ids:
        return []
    last: dict[UUID, datetime] = {}
    for statement in (
        select(MailDelivery.candidate_id, func.max(MailDelivery.created_at))
        .group_by(MailDelivery.candidate_id)
        .where(MailDelivery.candidate_id.in_(ids)),
        select(Interview.candidate_id, func.max(Interview.completed_at))
        .where(Interview.candidate_id.in_(ids), Interview.completed_at.is_not(None))
        .group_by(Interview.candidate_id),
    ):
        for candidate_id, when in await session.execute(statement):
            last[candidate_id] = max(when, last.get(candidate_id, when))
    earlier: dict[UUID, list[Earlier]] = defaultdict(list)
    for application, old in await session.execute(
        select(Application, Job)
        .join(Job, Job.id == Application.job_id)
        .where(Application.candidate_id.in_(ids), job_scope_clause(scope))
        .order_by(Application.created_at.desc(), Application.id.desc())
    ):
        earlier[application.candidate_id].append(
            Earlier(
                application.id,
                old.id,
                old.number,
                old.title,
                application.hiring_status,
                application.created_at,
            )
        )
    contacts = {
        row.candidate_id: cast(Contact, row.status)
        for row in await session.scalars(
            select(PastCandidateContact).where(
                PastCandidateContact.job_id == job.id, PastCandidateContact.candidate_id.in_(ids)
            )
        )
    }
    accounts = set(
        await session.scalars(
            select(CandidateAccount.candidate_id).where(
                CandidateAccount.candidate_id.in_(ids), CandidateAccount.status == "active"
            )
        )
    )
    addresses = {m.candidate.email.casefold() for m in found if m.candidate.email}
    blocked = {
        str(address).casefold()
        for address in await session.scalars(
            select(MailBlock.address).where(MailBlock.address.in_(addresses))
        )
    }
    return [
        Match(
            candidate=m.candidate,
            score=m.score,
            match_category=m.match_category,
            judged=m.judged,
            eligibility=m.eligibility,
            gates=m.gates,
            reasons=m.reasons,
            missing=m.missing,
            relevant_months=m.relevant_months,
            similarity=m.similarity,
            last_contact=last.get(m.candidate.id),
            kept_until=m.kept_until,
            earlier=earlier.get(m.candidate.id, []),
            contact=contacts.get(m.candidate.id),
            can_email=bool(m.candidate.email) and str(m.candidate.email).casefold() not in blocked,
            has_account=m.candidate.id in accounts,
        )
        for m in found
    ]


# Writing to them


@dataclass(frozen=True, slots=True)
class Letter:
    """The email as the recruiter read and changed it."""

    subject: str
    body: str


LETTERS: dict[Literal["invited", "added"], Letter] = {
    "invited": Letter(
        "A job that may suit you: {{job}} at {{company}}",
        """Hello {{first_name}},

You told us that we may keep your details and write to you about other jobs. We are looking for somebody for {{job}}, and your experience looks like a good fit.

If you would like to apply, sign in and say yes here: {{portal_link}}
We will use the resume we already have. If you would rather not, you can say no there, or do nothing.

You can also ask us there not to keep your details for other jobs any more.

Kind regards,
{{sender}}
{{company}}""",  # noqa: E501
    ),
    "added": Letter(
        "We are considering you for {{job}} at {{company}}",
        """Hello {{first_name}},

You told us that we may keep your details and look at them for other jobs. We are looking for somebody for {{job}}, and we would like to consider you for it with the resume we already have.

You don't need to do anything. If you would rather not be considered, reply to {{support_email}} and we will take you out.

You can see this application, and ask us not to keep your details for other jobs any more, here: {{portal_link}}

Kind regards,
{{sender}}
{{company}}""",  # noqa: E501
    ),
}
"""What the recruiter starts from; they read it and may change it before it goes."""


async def _reachable(
    session: AsyncSession, actor: Actor, job: Job, candidate_id: UUID, now: datetime
) -> Candidate:
    """The person, if they may still be found for this job. Anybody else doesn't exist here."""
    if job.status not in OPEN_FOR:
        raise Conflict("job-not-open", "Open the job before you write to anybody about it")
    candidate = await session.scalar(
        select(Candidate).where(Candidate.id == candidate_id).with_for_update()
    )
    consent = await standing(session, actor.organization_id, candidate_id, now)
    if candidate is None or consent is None or candidate.resume_document_id is None:
        raise NotFound("candidate-not-found", "No such candidate")
    if await session.scalar(
        select(Application.id).where(
            Application.job_id == job.id, Application.candidate_id == candidate_id
        )
    ):
        raise Conflict("already-applied", "They are in this job already")
    return candidate


async def _once(session: AsyncSession, job: Job, candidate_id: UUID) -> PastCandidateContact | None:
    found: PastCandidateContact | None = await session.scalar(
        select(PastCandidateContact).where(
            PastCandidateContact.job_id == job.id, PastCandidateContact.candidate_id == candidate_id
        )
    )
    return found


async def _check_address(session: AsyncSession, candidate: Candidate) -> str:
    if not candidate.email:
        raise Conflict("no-address", "There is no email address for them")
    if await session.scalar(
        select(MailBlock.id).where(MailBlock.address == candidate.email).limit(1)
    ):
        raise Conflict("email-stopped", "They get no more emails from you")
    return str(candidate.email)


async def invite(
    session: AsyncSession,
    actor: Actor,
    job: Job,
    candidate_id: UUID,
    words: Letter,
    *,
    settings: IdentitySettings,
    mail: MailSettings,
    now: datetime | None = None,
) -> PastCandidateContact:
    """Asks somebody whether they want to apply. Nothing is made until they say yes in the
    portal; so they need a portal account."""
    moment = now or datetime.now(UTC)
    candidate = await _reachable(session, actor, job, candidate_id, moment)
    if await _once(session, job, candidate_id) is not None:
        raise Conflict("already-contacted", "They were already written to about this job")
    account = await session.scalar(
        select(CandidateAccount).where(
            CandidateAccount.candidate_id == candidate_id, CandidateAccount.status == "active"
        )
    )
    if account is None:
        raise Conflict("no-account", "They have no portal account; add them to the job instead")
    address = await _check_address(session, candidate)
    subject, body = check(words.subject, words.body)
    organization = await session.get_one(Organization, actor.organization_id)
    company = (await brand(session, organization.id)).name
    portal = settings.candidate_origin.rstrip("/")
    support = organization.support_email or settings.support_email
    sender = await session.get_one(User, actor.user_id)
    fields = {
        "name": candidate.name,
        "first_name": first_name(candidate.name),
        "job": job.title,
        "company": company,
        "sender": sender.name,
        "support_email": support,
        "portal_link": f"{portal}/future-jobs",
    }
    subject, body = " ".join(fill(subject, fields).split()), fill(body, fields)
    link = stopping.token(mail, organization.id, candidate.id)
    delivery = await queue_mail(
        session,
        organization_id=organization.id,
        candidate_id=candidate.id,
        template="candidate_message",
        to=address,
        locale=account.locale,
        context={
            "subject": subject,
            "body": body,
            "organization": company,
            "support_email": support,
            "stop_link": f"{portal}/emails/{link}",
        },
        headers={
            "List-Unsubscribe": f"<{portal}/api/v1/mail/preferences/{link}/stop>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    row = PastCandidateContact(
        organization_id=organization.id,
        job_id=job.id,
        candidate_id=candidate.id,
        delivery_id=delivery,
        action="invited",
        status="waiting",
        subject=subject,
        body=body,
        created_by=actor.user_id,
    )
    session.add(row)
    await session.flush()
    await record(
        session,
        actor,
        "candidate.invited_to_apply",
        "candidate",
        candidate.id,
        details={"job_id": str(job.id), "source": SOURCE},
    )
    return row


async def _apply(
    session: AsyncSession, job: Job, candidate: Candidate, created_by: UUID | None
) -> Application:
    """Their application for the job, with a copy of the resume they are known by. The copy is
    this job's: it goes when the job's documents go, and the first one stays where it was sent."""
    original = await session.get_one(Document, candidate.resume_document_id)
    await one_at_a_time(session, job.organization_id)
    resume = Document(
        organization_id=job.organization_id,
        kind="resume",
        job_id=job.id,
        candidate_id=candidate.id,
        filename=original.filename,
        content_type=original.content_type,
        size=original.size,
        sha256=original.sha256,
        blob_path=original.blob_path,
        status="parsed",
        text=original.text,
        pages=original.pages,
        language=original.language,
        flags={**(original.flags or {}), "duplicate_of": str(original.id)},
        extraction=original.extraction,
        embedding=original.embedding,
        embedding_model=original.embedding_model,
        embedding_dimensions=original.embedding_dimensions,
        created_by=created_by,
    )
    session.add(resume)
    await session.flush()
    application = Application(
        organization_id=job.organization_id,
        candidate_id=candidate.id,
        job_id=job.id,
        document_id=resume.id,
        stage="parsed",
        source=SOURCE,
        created_by=created_by,
    )
    session.add(application)
    await session.flush()
    await passages.copy(session, source=original.id, target=resume.id)
    await session.flush()
    await search.refresh(session, candidate.id)
    await announce(
        session, job.organization_id, "application.created", application_data(application)
    )
    return application


async def add(
    session: AsyncSession,
    actor: Actor,
    scope: ResourceScope,
    job: Job,
    candidate_id: UUID,
    words: Letter,
    *,
    settings: IdentitySettings,
    mail: MailSettings,
    now: datetime | None = None,
) -> PastCandidateContact:
    """Puts somebody in the job and tells them, in one step: if the email can't go, nothing
    happens."""
    moment = now or datetime.now(UTC)
    candidate = await _reachable(session, actor, job, candidate_id, moment)
    row = await _once(session, job, candidate_id)
    if row is not None and row.status == "declined":
        raise Conflict("declined", "They said no to this job")
    await _check_address(session, candidate)
    application = await _apply(session, job, candidate, actor.user_id)
    batch = await messages.send(
        session,
        actor,
        scope,
        [application.id],
        messages.Draft("general", words.subject, words.body),
        settings=settings,
        mail=mail,
        now=moment,
    )
    if row is None:
        row = PastCandidateContact(
            organization_id=actor.organization_id,
            job_id=job.id,
            candidate_id=candidate.id,
            created_by=actor.user_id,
        )
        session.add(row)
    row.application_id, row.action, row.status = application.id, "added", "added"
    row.subject, row.body = batch.subject, batch.body
    await session.flush()
    await record(
        session,
        actor,
        "candidate.added_from_past",
        "application",
        application.id,
        details={"job_id": str(job.id), "source": SOURCE},
    )
    return row


# Their answer, in the portal


@dataclass(frozen=True, slots=True)
class Invited:
    contact: PastCandidateContact
    job: Job


async def invitations(session: AsyncSession, account: CandidateAccount) -> list[Invited]:
    """The jobs they were asked about and haven't answered, while the job is still open."""
    rows = await session.execute(
        select(PastCandidateContact, Job)
        .join(Job, Job.id == PastCandidateContact.job_id)
        .where(
            PastCandidateContact.candidate_id == account.candidate_id,
            PastCandidateContact.status == "waiting",
            Job.status.in_(OPEN_FOR),
        )
        .order_by(PastCandidateContact.created_at.desc())
    )
    return [Invited(row[0], row[1]) for row in rows]


async def reply(
    session: AsyncSession,
    account: CandidateAccount,
    contact_id: UUID,
    accept: bool,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
) -> PastCandidateContact:
    row = await session.scalar(
        select(PastCandidateContact)
        .where(
            PastCandidateContact.id == contact_id,
            PastCandidateContact.candidate_id == account.candidate_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("invitation-not-found", "No such invitation")
    if row.status != "waiting":
        raise Conflict("already-answered", "You have answered this already")
    job = await session.get_one(Job, row.job_id)
    if accept:
        if job.status not in OPEN_FOR:
            raise Conflict("job-not-open", "This job is no longer open")
        candidate = await session.get_one(Candidate, account.candidate_id)
        application = await session.scalar(
            select(Application).where(
                Application.job_id == job.id, Application.candidate_id == candidate.id
            )
        ) or await _apply(session, job, candidate, None)
        row.application_id = application.id
    row.status, row.answered_at = "accepted" if accept else "declined", datetime.now(UTC)
    await session.flush()
    await _audit.append(
        session,
        account.organization_id,
        AuditEntry(
            action="candidate.invitation_accepted" if accept else "candidate.invitation_declined",
            resource_type="candidate",
            resource_id=str(account.candidate_id),
            actor_type="candidate",
            actor_id=str(account.id),
            ip=ip,
            user_agent=user_agent,
            details={"job_id": str(job.id)},
        ),
    )
    return row
