"""Blind scoring over HTTP (ADR-0107): asking people to score an interview by themselves, their own
sheet, and how far people agree with each other and with the AI.

While someone's sheet is open, every route that shows what the AI made of the interview answers
them 409 `scoring-open`, and lists say `score_hidden`. Their scores are saved question by question
with `PUT /interviews/{id}/questions/{id}/human-scores`; submitting settles them."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import may_change_interview, own_tenant, scoped_interview
from hirevion_api.authz import Principal, requires
from hirevion_api.evaluation.schemas import HumanScoreResponse
from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_core.evaluation import human_agreement, sheets
from hirevion_core.evaluation.registry import DIMENSIONS
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import HumanScoreSheet
from hirevion_core.reports.data import user_names

router = api_router(tags=["evaluation"])

Reads = Annotated[Principal, requires("reports.interview.view")]
Measures = Annotated[Principal, requires("reports.analytics.view")]
MANAGES = "interviews.manage"


class SheetBody(BaseModel):
    reviewer_id: UUID | None = None
    """Who should score the interview; yourself when left out. Asking someone else needs
    `interviews.manage` and adds them to the interview's reviewers."""


class SheetStatus(BaseModel):
    """Who is scoring an interview blind and whether they are done. Never their scores."""

    id: UUID
    interview_id: UUID
    reviewer_id: UUID
    reviewer_name: str
    requested_by_name: str | None
    """Null when they started it themselves."""
    status: Literal["open", "submitted"]
    created_at: datetime
    submitted_at: datetime | None


class SheetList(BaseModel):
    items: list[SheetStatus]
    can_ask: bool
    """Whether this reader may ask others to score the interview, and take a request back."""


class SheetQuestion(BaseModel):
    """An answered question as the AI's evaluator read it."""

    question_id: UUID
    kind: str
    skill: str | None
    difficulty: str | None
    text: str
    answer: str
    expected_concepts: list[str]
    parent_question: str | None
    """For a follow-up: the question it follows."""


class ScoreSheet(SheetStatus):
    dimensions: list[str]
    """What each answer is scored on, 0 to 10; score the ones you can judge, at least one."""
    questions: list[SheetQuestion]
    scores: list[HumanScoreResponse]
    """Your own scores so far."""
    missing: list[UUID]
    """The questions that still need a score before the sheet can be submitted."""


class WaitingSheet(BaseModel):
    id: UUID
    interview_id: UUID
    reference: str
    candidate_name: str
    job_title: str
    requested_by_name: str | None
    created_at: datetime


class WaitingSheets(BaseModel):
    items: list[WaitingSheet]


class AgreementFigures(BaseModel):
    """Null figures while there are too few pairs to say anything."""

    answers: int
    weighted_kappa: float | None
    """Quadratic weights: 0 is what chance gives, 1 is perfect agreement."""
    spearman: float | None
    mean_difference: float | None
    """The AI's score minus the person's (positive: the AI is kinder); null between people."""
    mean_abs_diff: float | None
    within_one: float | None
    """The share of scores within one point of each other."""


class AgreementComparison(AgreementFigures):
    """On the questions' overall scores, and per dimension."""

    interviews: int
    enough: bool
    meets_target: bool | None
    by_dimension: dict[str, AgreementFigures]


class AgreementMinimum(BaseModel):
    interviews: int
    answers: int


class HumanAgreementResponse(BaseModel):
    minimum: AgreementMinimum
    """Nothing is said below these."""
    target_kappa: float
    interviews: int
    """Interviews someone scored blind and submitted."""
    scored_by_two: int
    reviewers: int
    open_sheets: int
    human_human: AgreementComparison
    human_ai: AgreementComparison
    ai_as_close_as_people: bool | None
    """Whether the AI agrees with people about as well as they do with each other."""


def _status(row: HumanScoreSheet, people: dict[UUID, str]) -> SheetStatus:
    return SheetStatus(
        id=row.id,
        interview_id=row.interview_id,
        reviewer_id=row.reviewer_id,
        reviewer_name=people.get(row.reviewer_id, "A reviewer"),
        requested_by_name=people.get(row.requested_by) if row.requested_by else None,
        status="open" if row.submitted_at is None else "submitted",
        created_at=row.created_at,
        submitted_at=row.submitted_at,
    )


async def _names(session: AsyncSession, rows: list[HumanScoreSheet]) -> dict[UUID, str]:
    return await user_names(
        session, {*(r.reviewer_id for r in rows), *(r.requested_by for r in rows)}
    )


async def _sheet(session: AsyncSession, sheet: sheets.Sheet) -> ScoreSheet:
    status = _status(sheet.row, await _names(session, [sheet.row]))
    return ScoreSheet(
        **status.model_dump(),
        dimensions=list(DIMENSIONS),
        questions=[
            SheetQuestion.model_validate(question, from_attributes=True)
            for question in sheet.questions
        ],
        scores=[
            HumanScoreResponse(
                question_id=score.question_id,
                dimensions={k: float(v) for k, v in score.dimensions.items()},
                note=score.note,
                updated_at=score.updated_at,
            )
            for score in sheet.scores
        ],
        missing=sheet.missing,
    )


@router.post("/interviews/{interview_id}/score-sheets", status_code=201)
async def open_score_sheet(
    interview_id: UUID, body: SheetBody, request: Request, principal: Reads
) -> SheetStatus:
    """Starts scoring the interview blind, or asks someone else to. Until they submit, that
    person can't see the AI's scores or anyone else's for it. Refused (409 `already-seen`) for
    someone who has opened the AI's evaluation. Asking again gives the same open sheet."""
    other = body.reviewer_id is not None and body.reviewer_id != principal.user_id
    if other and MANAGES not in principal.permissions:
        raise ProblemError(403, "forbidden", "You don't have permission to do this")
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id, changes=other)
        row = await sheets.start_sheet(
            session, principal.actor(request), interview, body.reviewer_id
        )
        return _status(row, await _names(session, [row]))


@router.get("/interviews/{interview_id}/score-sheets")
async def list_score_sheets(interview_id: UUID, request: Request, principal: Reads) -> SheetList:
    """Who has been asked to score the interview, and who has finished."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        rows = await sheets.list_sheets(session, interview.id)
        people = await _names(session, rows)
        can_ask = await may_change_interview(session, principal, interview_id)
    return SheetList(items=[_status(row, people) for row in rows], can_ask=can_ask)


@router.get("/interviews/{interview_id}/score-sheets/mine")
async def my_score_sheet(interview_id: UUID, request: Request, principal: Reads) -> ScoreSheet:
    """The signed-in person's own sheet: the questions with the answers as they were
    transcribed, and their scores so far."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        return await _sheet(session, await sheets.own_sheet(session, interview, principal.user_id))


@router.post("/interviews/{interview_id}/score-sheets/mine/submit")
async def submit_my_score_sheet(
    interview_id: UUID, request: Request, principal: Reads
) -> ScoreSheet:
    """Settles your scores: they can't change afterwards, they count in the agreement report, and
    the AI's evaluation opens to you. Every answered question needs at least one score."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        return await _sheet(
            session, await sheets.submit_sheet(session, principal.actor(request), interview)
        )


@router.delete("/interviews/{interview_id}/score-sheets/{sheet_id}", status_code=204)
async def cancel_score_sheet(
    interview_id: UUID, sheet_id: UUID, request: Request, principal: Reads
) -> None:
    """Takes back an open sheet with the scores on it: your own, or anyone's with
    `interviews.manage`. Submitted scores stay."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        await sheets.cancel_sheet(
            session,
            principal.actor(request),
            interview,
            sheet_id,
            may_manage=await may_change_interview(session, principal, interview_id),
        )


@router.get("/evaluation/score-sheets")
async def score_sheets_waiting_for_me(request: Request, principal: Reads) -> WaitingSheets:
    """The interviews the signed-in person still has to score, longest waiting first."""
    async with own_tenant(request, principal) as session:
        rows = await sheets.waiting_for(session, principal.user_id)
        people = await _names(session, [sheet for sheet, *_ in rows])
    return WaitingSheets(
        items=[
            WaitingSheet(
                id=sheet.id,
                interview_id=interview.id,
                reference=reference(interview.number),
                candidate_name=candidate.name,
                job_title=job.title,
                requested_by_name=people.get(sheet.requested_by) if sheet.requested_by else None,
                created_at=sheet.created_at,
            )
            for sheet, interview, candidate, job in rows
        ]
    )


@router.get("/evaluation/agreement")
async def human_agreement_report(request: Request, principal: Measures) -> HumanAgreementResponse:
    """How far people who scored the same interviews blind agree with each other, and with the
    AI: weighted kappa and the mean difference, overall and per dimension. Below the minimum
    number of interviews it gives the counts and no figure."""
    async with own_tenant(request, principal) as session:
        report = await human_agreement.agreement_report(session)
    return HumanAgreementResponse.model_validate(report)
