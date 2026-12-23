"""A job's own rounds (ADR-0124): Round 1, Round 2, HR, whatever the team calls them.

- **A round is where a candidate stands, not what was decided.** The nine hiring statuses and the
  final decision (`hiring.workflow`) stay as they are; nothing here changes them.
- **Only a person moves a candidate,** one or many at once, with a reason that is kept. Shortlisting
  someone who is in no round yet puts them into the first: that is the same person's decision.
- **Rounds are archived, never deleted,** and only once nobody undecided is in them.
- A job without rounds works as it always did.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.hiring.workflow import DECISION_STATUSES
from hirevion_core.models import (
    Application,
    Candidate,
    Interview,
    InterviewTemplate,
    Job,
    JobRound,
    OrganizationSettings,
    RoundMove,
    User,
)
from hirevion_core.models.interview import ACTIVE_STATUSES
from hirevion_core.models.job_round import ROUND_KINDS

MAX_ROUNDS = 12
MAX_BULK = 500
NAME_MAX = 80
INSTRUCTIONS_MAX = 4000
REASON_MAX = 1000
SUGGESTED = (("Round 1", "ai_interview"), ("Round 2", "live_interview"), ("HR", "hr"))
"""What a job is offered when the organisation has no rounds of its own to start from."""


@dataclass(frozen=True, slots=True)
class RoundInput:
    name: str
    kind: str
    id: UUID | None = None
    owner_id: UUID | None = None
    instructions: str = ""
    interview_template_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RoundCount:
    waiting: int = 0
    """In the round, and nothing decided yet."""
    decided: int = 0
    """Selected or rejected while they were in it."""


@dataclass(frozen=True, slots=True)
class Moved:
    application_id: UUID
    name: str
    from_round_id: UUID | None


@dataclass(frozen=True, slots=True)
class NotMoved:
    application_id: UUID
    name: str
    code: str
    """`already-there`, `decided` or `interview-active`."""


@dataclass(slots=True)
class MoveResult:
    moved: list[Moved] = field(default_factory=list)
    skipped: list[NotMoved] = field(default_factory=list)


def _words(value: str, name: str, longest: int, *, needed: bool = False) -> str:
    text = value.strip()
    if (needed and not text) or len(text) > longest:
        raise Invalid(f"invalid-{name}", f"Write 1 to {longest} characters", field=name)
    return text


def _checked(rounds: Sequence[RoundInput]) -> list[RoundInput]:
    """The rounds as they'll be stored; a problem is reported once, for the first round it's in."""
    if len(rounds) > MAX_ROUNDS:
        raise Invalid("too-many-rounds", f"A job has at most {MAX_ROUNDS} rounds", field="rounds")
    seen: set[str] = set()
    found: list[RoundInput] = []
    for given in rounds:
        name = " ".join(_words(given.name, "name", NAME_MAX, needed=True).split())
        if name.casefold() in seen:
            raise Invalid("duplicate-round", f"Two rounds are called {name}", field="rounds")
        seen.add(name.casefold())
        if given.kind not in ROUND_KINDS:
            raise Invalid("invalid-kind", "Choose what kind of round it is", field="kind")
        found.append(
            RoundInput(
                name=name,
                kind=given.kind,
                id=given.id,
                owner_id=given.owner_id,
                instructions=_words(given.instructions, "instructions", INSTRUCTIONS_MAX),
                # Only an AI interview has a set-up of its own.
                interview_template_id=(
                    given.interview_template_id if given.kind == "ai_interview" else None
                ),
            )
        )
    return found


async def job_rounds(
    session: AsyncSession, job_id: UUID, *, archived: bool = False
) -> list[JobRound]:
    """The job's rounds in order; with `archived`, those put away too, last."""
    statement = select(JobRound).where(JobRound.job_id == job_id)
    if not archived:
        statement = statement.where(JobRound.archived_at.is_(None))
    order = (JobRound.archived_at.nulls_first(), JobRound.position, JobRound.id)
    return list((await session.scalars(statement.order_by(*order))).all())


async def round_counts(session: AsyncSession, job_id: UUID) -> dict[UUID | None, RoundCount]:
    """How many of the job's candidates stand in each round; None is those in no round yet."""
    decided = Application.hiring_status.in_(DECISION_STATUSES)
    rows = await session.execute(
        select(Application.round_id, func.count().filter(~decided), func.count().filter(decided))
        .where(Application.job_id == job_id)
        .group_by(Application.round_id)
    )
    return {row[0]: RoundCount(row[1], row[2]) for row in rows}


async def default_rounds(session: AsyncSession) -> list[RoundInput]:
    """The rounds the organisation starts a new job with; none until it says so."""
    row = await session.scalar(select(OrganizationSettings))
    return [
        RoundInput(
            name=str(item.get("name", "")),
            kind=str(item.get("kind", "other")),
            instructions=str(item.get("instructions", "")),
        )
        for item in (row.hiring_rounds if row else None) or []
    ]


def suggested_rounds() -> list[RoundInput]:
    return [RoundInput(name=name, kind=kind) for name, kind in SUGGESTED]


async def save_default_rounds(
    session: AsyncSession, actor: Actor, rounds: Sequence[RoundInput]
) -> list[RoundInput]:
    """The rounds new jobs start with. Jobs that have rounds keep theirs."""
    checked = _checked(rounds)
    row = await session.scalar(select(OrganizationSettings).with_for_update())
    if row is None:
        row = OrganizationSettings(organization_id=actor.organization_id)
        session.add(row)
    before = [item.get("name") for item in row.hiring_rounds or []]
    row.hiring_rounds = [
        {"name": r.name, "kind": r.kind, "instructions": r.instructions} for r in checked
    ]
    await session.flush()
    await record(
        session,
        actor,
        "organization.rounds_changed",
        "organization",
        actor.organization_id,
        details={"from": before, "to": [r.name for r in checked]},
    )
    return checked


async def _references(
    session: AsyncSession, rounds: Sequence[RoundInput], current: dict[UUID, JobRound]
) -> None:
    """Whom and what the rounds newly name. An owner who left since, or a template archived since,
    doesn't stop someone from changing the rest."""
    had = [current[r.id] for r in rounds if r.id is not None and r.id in current]
    owners = {r.owner_id for r in rounds if r.owner_id is not None} - {r.owner_id for r in had}
    if owners:
        found = set(
            (
                await session.scalars(
                    select(User.id).where(User.id.in_(owners), User.status != "disabled")
                )
            ).all()
        )
        if found != owners:
            raise Invalid("invalid-user", "Choose someone in this organisation", field="owner_id")
    templates = {r.interview_template_id for r in rounds if r.interview_template_id is not None} - {
        r.interview_template_id for r in had
    }
    if templates:
        live = set(
            (
                await session.scalars(
                    select(InterviewTemplate.id).where(
                        InterviewTemplate.id.in_(templates), InterviewTemplate.status == "active"
                    )
                )
            ).all()
        )
        if live != templates:
            raise Invalid(
                "template-unavailable", "Choose an active template", field="interview_template_id"
            )


async def set_rounds(
    session: AsyncSession, actor: Actor, job_id: UUID, rounds: Sequence[RoundInput]
) -> list[JobRound]:
    """The job's rounds, all at once and in order: those with an `id` are kept and changed, those
    without are new, and those left out are archived. Refused as a whole when an undecided
    candidate stands in one that would be archived."""
    checked = _checked(rounds)
    # The job's row is the lock: two people arranging the rounds at once take turns.
    job = await session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise NotFound("job-not-found", "No such job")
    now = datetime.now(UTC)
    current = {row.id: row for row in await job_rounds(session, job_id)}
    await _references(session, checked, current)
    before = [row.name for row in current.values()]
    kept = {r.id for r in checked if r.id is not None}
    if unknown := kept - current.keys():
        raise NotFound("round-not-found", f"No such round of this job: {min(unknown)}")
    counts = await round_counts(session, job_id)
    leaving = [row for row in current.values() if row.id not in kept]
    for row in leaving:
        waiting = counts.get(row.id, RoundCount()).waiting
        if waiting:
            raise Conflict(
                "round-in-use",
                f"{waiting} candidates are in {row.name}: move them to another round first",
            )
        row.archived_at = now
    # Names are unique among a job's rounds: free them all before two of them swap theirs.
    for given in checked:
        if given.id is not None and current[given.id].name != given.name:
            current[given.id].name = f"~{given.id}"
    await session.flush()
    ordered: list[JobRound] = []
    for position, given in enumerate(checked, start=1):
        if given.id is not None:
            row = current[given.id]
        else:
            row = JobRound(organization_id=actor.organization_id, job_id=job_id)
            session.add(row)
        row.position = position
        row.name = given.name
        row.kind = given.kind
        row.owner_id = given.owner_id
        row.instructions = given.instructions
        row.interview_template_id = given.interview_template_id
        ordered.append(row)
    await session.flush()
    await record(
        session,
        actor,
        "job.rounds_changed",
        "job",
        job_id,
        details={"from": before, "to": [row.name for row in ordered]},
    )
    return ordered


async def start_with_defaults(session: AsyncSession, actor: Actor, job_id: UUID) -> None:
    """A new job gets the organisation's rounds, when it has any."""
    defaults = await default_rounds(session)
    if defaults:
        await set_rounds(session, actor, job_id, defaults)


def _reason(value: str | None) -> str:
    text = (value or "").strip()[:REASON_MAX]
    if not text:
        raise Invalid("reason-required", "Say why", field="reason")
    return text


async def _round(session: AsyncSession, job_id: UUID, round_id: UUID) -> JobRound:
    row = await session.get(JobRound, round_id)
    if row is None or row.job_id != job_id:
        raise NotFound("round-not-found", "No such round of this job")
    if row.archived_at is not None:
        raise Conflict("round-archived", f"{row.name} is archived: choose another round")
    return row


async def move(
    session: AsyncSession,
    actor: Actor,
    job_id: UUID,
    application_ids: Sequence[UUID],
    round_id: UUID,
    *,
    reason: str | None,
    preview: bool = False,
) -> MoveResult:
    """Moves candidates of a job to one of its rounds. Those who can't move are left where they
    are, each with why. `preview` answers the same without changing anything, or needing a
    reason."""
    ids = list(dict.fromkeys(application_ids))
    if not ids or len(ids) > MAX_BULK:
        raise Invalid(
            "invalid-selection", f"Choose 1 to {MAX_BULK} candidates", field="application_ids"
        )
    why = "" if preview else _reason(reason)
    target = await _round(session, job_id, round_id)
    statement = (
        select(Application)
        .where(Application.id.in_(ids), Application.job_id == job_id)
        .order_by(Application.id)
        .execution_options(populate_existing=True)
    )
    applications = list(
        (await session.scalars(statement if preview else statement.with_for_update())).all()
    )
    if len(applications) != len(ids):
        raise NotFound("application-not-found", "No such application for this job")
    names = {
        row[0]: row[1]
        for row in await session.execute(
            select(Candidate.id, Candidate.name).where(
                Candidate.id.in_([a.candidate_id for a in applications])
            )
        )
    }
    busy = set(
        (
            await session.scalars(
                # An interview belongs to the round it was set up for; one from before the job had
                # rounds, or its candidate a round, holds nobody back.
                select(Interview.application_id).where(
                    Interview.application_id.in_(ids),
                    Interview.status.in_(ACTIVE_STATUSES),
                    Interview.round_id.is_not(None),
                )
            )
        ).all()
    )
    order = {application_id: place for place, application_id in enumerate(ids)}
    result = MoveResult()
    for application in sorted(applications, key=lambda a: order[a.id]):
        name = names.get(application.candidate_id, "")
        code = (
            "already-there"
            if application.round_id == target.id
            else "decided"
            if application.hiring_status in DECISION_STATUSES
            else "interview-active"
            if application.id in busy
            else None
        )
        if code is not None:
            result.skipped.append(NotMoved(application.id, name, code))
            continue
        result.moved.append(Moved(application.id, name, application.round_id))
        if not preview:
            await _place(session, actor, application, target, why)
    return result


async def _place(
    session: AsyncSession, actor: Actor, application: Application, target: JobRound, reason: str
) -> None:
    previous = application.round_id
    session.add(
        RoundMove(
            organization_id=application.organization_id,
            application_id=application.id,
            from_round_id=previous,
            to_round_id=target.id,
            actor_id=actor.user_id,
            reason=reason,
        )
    )
    application.round_id = target.id
    await session.flush()
    await record(
        session,
        actor,
        "hiring.round_changed",
        "application",
        application.id,
        details={
            "job_id": str(application.job_id),
            "candidate_id": str(application.candidate_id),
            "from": str(previous) if previous else None,
            "to": str(target.id),
            "round": target.name,
            "reason": reason,
        },
    )


SHORTLISTED = "Shortlisted"


async def enter_first(
    session: AsyncSession,
    actor: Actor,
    application: Application,
    *,
    reason: str | None,
) -> None:
    """Someone shortlisted a candidate who is in no round yet: they start in the first one."""
    if application.round_id is not None:
        return
    first = await session.scalar(
        select(JobRound)
        .where(JobRound.job_id == application.job_id, JobRound.archived_at.is_(None))
        .order_by(JobRound.position, JobRound.id)
        .limit(1)
    )
    if first is not None:
        await _place(session, actor, application, first, (reason or "").strip() or SHORTLISTED)


async def round_of(session: AsyncSession, application: Application) -> JobRound | None:
    """The round an AI interview for this application is held for: the one the candidate is in,
    when it is an AI interview round."""
    if application.round_id is None:
        return None
    row = await session.get(JobRound, application.round_id)
    return row if row is not None and row.kind == "ai_interview" else None


async def moves(session: AsyncSession, application_id: UUID) -> list[RoundMove]:
    """Every move of the application, newest first."""
    rows = await session.scalars(
        select(RoundMove)
        .where(RoundMove.application_id == application_id)
        .order_by(RoundMove.created_at.desc(), RoundMove.id.desc())
    )
    return list(rows.all())
