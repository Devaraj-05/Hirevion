"""A job's own rounds (ADR-0124): arranging them, moving candidates between them, what a person
noted in one, and the rounds the organisation starts a new job with."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.review.schemas import HiringInputBody, HiringInputResponse
from hirevion_api.routing import api_router
from hirevion_core.access.errors import NotFound, Refused
from hirevion_core.access.scope import resource_scope
from hirevion_core.hiring import inputs, rounds
from hirevion_core.hiring.rounds import RoundCount, RoundInput
from hirevion_core.jobs import jobs
from hirevion_core.models import (
    Application,
    HiringInput,
    InterviewTemplate,
    JobRound,
)
from hirevion_core.reports.data import user_names

router = api_router(tags=["rounds"])

ViewsJobs = Annotated[Principal, requires("jobs.view")]
ViewsCandidates = Annotated[Principal, requires("candidates.view")]
ManagesJobs = Annotated[Principal, requires("jobs.create")]
ManagesCandidates = Annotated[Principal, requires("candidates.manage")]
ManagesOrganization = Annotated[Principal, requires("admin.organization.manage")]

RoundKind = Literal["ai_interview", "live_interview", "assessment", "hr", "other"]
SkipCode = Literal["already-there", "decided", "interview-active"]


class DefaultRound(BaseModel):
    name: str = Field(max_length=200)
    kind: RoundKind
    instructions: str = Field(default="", max_length=8000)


class DefaultRounds(BaseModel):
    rounds: list[DefaultRound] = Field(max_length=50)


class RoundBody(DefaultRound):
    id: UUID | None = Field(None, description="A round that is there already; none for a new one.")
    owner_id: UUID | None = None
    interview_template_id: UUID | None = Field(
        None, description="An AI interview round's own set-up; the job's when none."
    )


class RoundsBody(BaseModel):
    rounds: list[RoundBody] = Field(
        max_length=50, description="All of the job's rounds, in order. One left out is archived."
    )


class RoundItem(BaseModel):
    id: UUID
    position: int
    name: str
    kind: RoundKind
    owner_id: UUID | None
    owner_name: str | None
    instructions: str
    interview_template_id: UUID | None
    interview_template_name: str | None
    waiting: int = Field(description="Candidates in the round about whom nothing is decided yet.")
    decided: int = Field(description="Those selected or rejected while they were in it.")
    archived: bool


class JobRounds(BaseModel):
    rounds: list[RoundItem]
    archived: list[RoundItem]
    unplaced: int = Field(description="Undecided candidates of the job in no round.")
    suggested: list[DefaultRound] = Field(
        description="What to start from while the job has no rounds: the organisation's, else "
        "Round 1, Round 2 and HR."
    )


class MoveBody(BaseModel):
    application_ids: list[UUID] = Field(min_length=1, max_length=500)
    round_id: UUID
    reason: str | None = Field(None, max_length=1000)
    preview: bool = Field(False, description="Says what would happen, and changes nothing.")


class MovedItem(BaseModel):
    application_id: UUID
    name: str
    from_round_id: UUID | None


class SkippedItem(BaseModel):
    application_id: UUID
    name: str
    code: SkipCode


class MoveResponse(BaseModel):
    moved: list[MovedItem]
    skipped: list[SkippedItem]


class RoundMoveItem(BaseModel):
    id: UUID
    from_round: str | None
    to_round: str | None
    actor_name: str
    reason: str
    created_at: datetime


class RoundNote(HiringInputResponse):
    round_id: UUID
    round_name: str


class ApplicationRounds(BaseModel):
    current: RoundItem | None
    rounds: list[RoundItem]
    moves: list[RoundMoveItem]
    notes: list[RoundNote] = Field(description="What people noted in the job's rounds.")
    can_note: bool = Field(description="Whether you may write about the round they are in.")


async def _reach(session: AsyncSession, principal: Principal, job_id: UUID) -> None:
    await jobs.require_in_scope(session, job_id, await resource_scope(session, principal.user_id))


async def _items(
    session: AsyncSession, rows: Sequence[JobRound], counts: dict[UUID | None, RoundCount]
) -> list[RoundItem]:
    people = await user_names(session, {row.owner_id for row in rows})
    wanted = {row.interview_template_id for row in rows if row.interview_template_id}
    templates = (
        {
            row[0]: row[1]
            for row in await session.execute(
                select(InterviewTemplate.id, InterviewTemplate.name).where(
                    InterviewTemplate.id.in_(wanted)
                )
            )
        }
        if wanted
        else {}
    )
    none = RoundCount()
    return [
        RoundItem(
            id=row.id,
            position=row.position,
            name=row.name,
            kind=row.kind,  # type: ignore[arg-type]
            owner_id=row.owner_id,
            owner_name=people.get(row.owner_id) if row.owner_id else None,
            instructions=row.instructions,
            interview_template_id=row.interview_template_id,
            interview_template_name=(
                templates.get(row.interview_template_id) if row.interview_template_id else None
            ),
            waiting=counts.get(row.id, none).waiting,
            decided=counts.get(row.id, none).decided,
            archived=row.archived_at is not None,
        )
        for row in rows
    ]


def _default(item: RoundInput) -> DefaultRound:
    return DefaultRound(name=item.name, kind=item.kind, instructions=item.instructions)  # type: ignore[arg-type]


async def _job_rounds(session: AsyncSession, job_id: UUID) -> JobRounds:
    counts = await rounds.round_counts(session, job_id)
    found = await _items(session, await rounds.job_rounds(session, job_id, archived=True), counts)
    live = [item for item in found if not item.archived]
    suggested = [] if live else await rounds.default_rounds(session) or rounds.suggested_rounds()
    return JobRounds(
        rounds=live,
        archived=[item for item in found if item.archived],
        unplaced=counts.get(None, RoundCount()).waiting,
        suggested=[_default(item) for item in suggested],
    )


@router.get("/jobs/{job_id}/rounds")
async def get_job_rounds(job_id: UUID, request: Request, principal: ViewsJobs) -> JobRounds:
    """The job's rounds in order, with how many candidates stand in each."""
    async with own_tenant(request, principal) as session:
        await _reach(session, principal, job_id)
        return await _job_rounds(session, job_id)


@router.put("/jobs/{job_id}/rounds")
async def set_job_rounds(
    job_id: UUID, body: RoundsBody, request: Request, principal: ManagesJobs
) -> JobRounds:
    """Arranges the job's rounds: adds, renames, reorders and archives them in one step. `409
    round-in-use` when a round to archive still has undecided candidates."""
    async with own_tenant(request, principal) as session:
        await _reach(session, principal, job_id)
        await rounds.set_rounds(
            session,
            principal.actor(request),
            job_id,
            [RoundInput(**item.model_dump()) for item in body.rounds],
        )
        return await _job_rounds(session, job_id)


@router.post("/jobs/{job_id}/rounds/moves")
async def move_between_rounds(
    job_id: UUID, body: MoveBody, request: Request, principal: ManagesCandidates
) -> MoveResponse:
    """Moves candidates to a round, with a reason. Those already there, decided about, or with an
    interview scheduled or under way stay where they are and are listed with why. With `preview`
    the same answer comes without changing anything."""
    async with own_tenant(request, principal) as session:
        await _reach(session, principal, job_id)
        result = await rounds.move(
            session,
            principal.actor(request),
            job_id,
            body.application_ids,
            body.round_id,
            reason=body.reason,
            preview=body.preview,
        )
        return MoveResponse(
            moved=[
                MovedItem(
                    application_id=m.application_id, name=m.name, from_round_id=m.from_round_id
                )
                for m in result.moved
            ],
            skipped=[
                SkippedItem(application_id=s.application_id, name=s.name, code=s.code)  # type: ignore[arg-type]
                for s in result.skipped
            ],
        )


async def _application(
    session: AsyncSession, principal: Principal, application_id: UUID
) -> Application:
    application = await session.get(Application, application_id)
    if application is None:
        raise NotFound("application-not-found", "No such application")
    try:
        await _reach(session, principal, application.job_id)
    except NotFound:  # out of reach looks the same as missing
        raise NotFound("application-not-found", "No such application") from None
    return application


def _may_note(principal: Principal, current: JobRound | None) -> bool:
    """The round's owner, whoever manages candidates, and hiring managers."""
    if current is None or current.kind == "ai_interview":
        return False  # the AI interview has its own evaluation and scores
    return (
        current.owner_id == principal.user_id
        or "candidates.manage" in principal.permissions
        or "hiring.input" in principal.permissions
    )


async def _application_rounds(
    session: AsyncSession, principal: Principal, application: Application
) -> ApplicationRounds:
    everything = await rounds.job_rounds(session, application.job_id, archived=True)
    names = {row.id: row.name for row in everything}
    current = next((row for row in everything if row.id == application.round_id), None)
    history = await rounds.moves(session, application.id)
    notes = [
        row for row in await inputs.all_inputs(session, application.id) if row.round_id is not None
    ]
    people = await user_names(
        session, {*(m.actor_id for m in history), *(n.author_id for n in notes)}
    )
    items = {item.id: item for item in await _items(session, everything, {})}

    def note(row: HiringInput, round_id: UUID) -> RoundNote:
        return RoundNote(
            id=row.id,
            author_id=row.author_id,
            author_name=people.get(row.author_id, ""),
            interview_id=row.interview_id,
            recommendation=row.recommendation,  # type: ignore[arg-type]
            ratings={k: int(v) for k, v in row.ratings.items()},
            rationale=row.rationale,
            created_at=row.created_at,
            round_id=round_id,
            round_name=names.get(round_id, ""),
        )

    return ApplicationRounds(
        current=items[current.id] if current is not None else None,
        rounds=[item for item in items.values() if not item.archived],
        moves=[
            RoundMoveItem(
                id=m.id,
                from_round=names.get(m.from_round_id) if m.from_round_id else None,
                to_round=names.get(m.to_round_id) if m.to_round_id else None,
                actor_name=people.get(m.actor_id, ""),
                reason=m.reason,
                created_at=m.created_at,
            )
            for m in history
        ],
        notes=[note(row, row.round_id) for row in notes if row.round_id is not None],
        can_note=_may_note(principal, current),
    )


@router.get("/applications/{application_id}/rounds")
async def get_application_rounds(
    application_id: UUID, request: Request, principal: ViewsCandidates
) -> ApplicationRounds:
    """Which round the candidate is in, every move with who and why, and what people noted."""
    async with own_tenant(request, principal) as session:
        application = await _application(session, principal, application_id)
        return await _application_rounds(session, principal, application)


@router.post("/applications/{application_id}/rounds/notes", status_code=201)
async def add_round_note(
    application_id: UUID, body: HiringInputBody, request: Request, principal: ViewsCandidates
) -> ApplicationRounds:
    """What a person saw in the round the candidate is in now: a recommendation, optional ratings
    and the reasons. For the round's owner, whoever manages candidates, and hiring managers. It
    informs the decision and moves nobody."""
    async with own_tenant(request, principal) as session:
        application = await _application(session, principal, application_id)
        current = (
            await session.get(JobRound, application.round_id) if application.round_id else None
        )
        if current is None or not _may_note(principal, current):
            raise Refused(
                "round-note-forbidden", "You can't write about the round this candidate is in"
            )
        await inputs.add_input(
            session,
            principal.actor(request),
            application,
            recommendation=body.recommendation,
            ratings=body.ratings,
            rationale=body.rationale,
            round_id=current.id,
        )
        return await _application_rounds(session, principal, application)


@router.get("/hiring-rounds/defaults")
async def get_default_rounds(request: Request, principal: ViewsJobs) -> DefaultRounds:
    """The rounds a new job starts with; none until the organisation chooses."""
    async with own_tenant(request, principal) as session:
        return DefaultRounds(rounds=[_default(r) for r in await rounds.default_rounds(session)])


@router.put("/hiring-rounds/defaults")
async def set_default_rounds(
    body: DefaultRounds, request: Request, principal: ManagesOrganization
) -> DefaultRounds:
    """Changes the rounds new jobs start with. Jobs that are there keep theirs."""
    async with own_tenant(request, principal) as session:
        saved = await rounds.save_default_rounds(
            session,
            principal.actor(request),
            [RoundInput(**item.model_dump()) for item in body.rounds],
        )
        return DefaultRounds(rounds=[_default(r) for r in saved])
