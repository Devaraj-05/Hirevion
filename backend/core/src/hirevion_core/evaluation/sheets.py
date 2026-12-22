"""Blind scoring (ADR-0107): two or more people score the same interview without seeing the AI's
scores or each other's, so their agreement means something.

- A **sheet** is one person's scoring of one interview. A person starts their own, or someone who
  manages interviews asks them to.
- While it is **open**, that person can't see the AI's evaluation, the reports made from it or
  anyone else's scores for that interview (`open_sheets`; the API refuses, and lists leave the
  score out). They read the questions, the answers and the recording, as the AI did.
- **Submitting** settles their scores: they can't change after that, and only submitted sheets
  count in the agreement report (`human_agreement`).
- Someone who has already opened the AI's evaluation of the interview, or scored it outside a
  sheet, can't start one: the audit log says who looked.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.evaluation.calibration import REVIEWABLE, own_scores
from hirevion_core.evaluation.inputs import load_inputs
from hirevion_core.hiring.scores import latest_evaluation
from hirevion_core.identity.grants import load_grants
from hirevion_core.interviews.assignment import set_reviewers
from hirevion_core.models import (
    AuditLog,
    Candidate,
    HumanScore,
    HumanScoreSheet,
    Interview,
    InterviewReviewer,
    Job,
    User,
)

SCORES_PERMISSION = "reports.interview.view"
# The views of an interview (`report.viewed`'s kind) that show what the AI made of it.
SHOWS_THE_EVALUATION = ("interview", "coding", "analytics", "evaluation", "candidate_report")
CANDIDATE_VIEWS = ("candidate", "candidate_360")
_LOOKED = ("report.viewed", "report.exported", "report.downloaded")


@dataclass(frozen=True, slots=True)
class SheetQuestion:
    """An answered question as the AI's evaluator reads it."""

    question_id: UUID
    kind: str
    skill: str | None
    difficulty: str | None
    text: str
    answer: str
    expected_concepts: list[str]
    parent_question: str | None
    """For a follow-up: the question it follows."""


@dataclass(frozen=True, slots=True)
class Sheet:
    row: HumanScoreSheet
    questions: list[SheetQuestion]
    scores: list[HumanScore]

    @property
    def missing(self) -> list[UUID]:
        """The questions still without a score."""
        scored = {score.question_id for score in self.scores}
        return [q.question_id for q in self.questions if q.question_id not in scored]


async def open_sheets(
    session: AsyncSession, reviewer_id: UUID, interview_ids: Iterable[UUID]
) -> set[UUID]:
    """Which of these interviews the person is scoring now, so must not see the AI's scores of."""
    wanted = list(interview_ids)
    if not wanted:
        return set()
    rows = await session.scalars(
        select(HumanScoreSheet.interview_id).where(
            HumanScoreSheet.reviewer_id == reviewer_id,
            HumanScoreSheet.interview_id.in_(wanted),
            HumanScoreSheet.submitted_at.is_(None),
        )
    )
    return set(rows.all())


async def refuse_while_scoring(
    session: AsyncSession, reviewer_id: UUID, *interview_ids: UUID
) -> None:
    if await open_sheets(session, reviewer_id, interview_ids):
        raise Conflict(
            "scoring-open",
            "Submit your own scores for this interview first: the AI's and other people's stay "
            "hidden until you do",
        )


async def _sheet_of(
    session: AsyncSession, interview_id: UUID, reviewer_id: UUID
) -> HumanScoreSheet | None:
    return await session.scalar(
        select(HumanScoreSheet).where(
            HumanScoreSheet.interview_id == interview_id,
            HumanScoreSheet.reviewer_id == reviewer_id,
        )
    )


async def has_seen(session: AsyncSession, user_id: UUID, interview: Interview) -> bool:
    """Whether the person has opened the AI's evaluation of the interview since it was made."""
    evaluation = await latest_evaluation(session, interview.id)
    if evaluation is None or evaluation.completed_at is None:
        return False
    kind = AuditLog.details["kind"].astext
    row = await session.scalar(
        select(AuditLog.id)
        .where(
            AuditLog.actor_id == str(user_id),
            AuditLog.occurred_at >= evaluation.completed_at,
            or_(
                and_(
                    AuditLog.action.in_(_LOOKED),
                    AuditLog.resource_type == "interview",
                    AuditLog.resource_id == str(interview.id),
                    kind.in_(SHOWS_THE_EVALUATION),
                ),
                and_(
                    AuditLog.action.in_(_LOOKED),
                    AuditLog.resource_type == "candidate",
                    AuditLog.resource_id == str(interview.candidate_id),
                    kind.in_(CANDIDATE_VIEWS),
                ),
                and_(
                    AuditLog.action == "score.modified",
                    AuditLog.resource_id == str(interview.id),
                ),
            ),
        )
        .limit(1)
    )
    return row is not None


async def _can_be_asked(session: AsyncSession, reviewer_id: UUID) -> None:
    user = await session.get(User, reviewer_id)
    if user is None or user.status == "disabled":
        raise Invalid(
            "invalid-reviewer", "Choose someone in this organisation", field="reviewer_id"
        )
    if SCORES_PERMISSION not in (await load_grants(session, reviewer_id)).permissions:
        raise Invalid(
            "reviewer-cannot-see-interviews",
            "That person's role can't open interviews",
            field="reviewer_id",
        )


async def start_sheet(
    session: AsyncSession, actor: Actor, interview: Interview, reviewer_id: UUID | None = None
) -> HumanScoreSheet:
    """Opens a sheet for the actor, or asks `reviewer_id` to fill one in (they are added to the
    interview's reviewers, so they can open it). Asking twice gives the same open sheet."""
    reviewer = reviewer_id or actor.user_id
    if interview.status not in REVIEWABLE:
        raise Conflict("not-reviewable", "The interview hasn't finished yet")
    existing = await _sheet_of(session, interview.id, reviewer)
    if existing is not None:
        if existing.submitted_at is not None:
            raise Conflict("already-scored", "Those scores are already submitted")
        return existing
    asked = reviewer != actor.user_id
    if asked:
        await _can_be_asked(session, reviewer)
    if await has_seen(session, reviewer, interview):
        raise Conflict(
            "already-seen",
            "Someone who has opened the AI's evaluation of this interview can't score it blind; "
            "ask someone who hasn't",
        )
    if await own_scores(session, interview.id, reviewer):
        raise Conflict(
            "already-scored", "This interview already has scores from this person, given openly"
        )
    if asked:
        current = list(
            (
                await session.scalars(
                    select(InterviewReviewer.user_id).where(
                        InterviewReviewer.interview_id == interview.id
                    )
                )
            ).all()
        )
        if reviewer not in current:
            await set_reviewers(session, actor, interview, [*current, reviewer])
    row = HumanScoreSheet(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        reviewer_id=reviewer,
        requested_by=actor.user_id if asked else None,
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:  # asked twice at once: the other one's sheet is the sheet
        opened = await _sheet_of(session, interview.id, reviewer)
        if opened is None:
            raise
        return opened
    await session.refresh(row)
    await record(
        session,
        actor,
        "evaluation.scoring_opened",
        "interview",
        interview.id,
        details={"reviewer_id": str(reviewer), "asked": asked},
    )
    return row


async def list_sheets(session: AsyncSession, interview_id: UUID) -> list[HumanScoreSheet]:
    rows = await session.scalars(
        select(HumanScoreSheet)
        .where(HumanScoreSheet.interview_id == interview_id)
        .order_by(HumanScoreSheet.created_at, HumanScoreSheet.id)
    )
    return list(rows.all())


async def waiting_for(
    session: AsyncSession, reviewer_id: UUID
) -> list[tuple[HumanScoreSheet, Interview, Candidate, Job]]:
    """The interviews the person still has to score, the longest waiting first."""
    rows = await session.execute(
        select(HumanScoreSheet, Interview, Candidate, Job)
        .join(Interview, Interview.id == HumanScoreSheet.interview_id)
        .join(Candidate, Candidate.id == Interview.candidate_id)
        .join(Job, Job.id == Interview.job_id)
        .where(HumanScoreSheet.reviewer_id == reviewer_id, HumanScoreSheet.submitted_at.is_(None))
        .order_by(HumanScoreSheet.created_at, HumanScoreSheet.id)
    )
    return [(row[0], row[1], row[2], row[3]) for row in rows]


async def _questions(session: AsyncSession, interview: Interview) -> list[SheetQuestion]:
    inputs = await load_inputs(session, interview)
    return [
        SheetQuestion(
            question_id=UUID(case.question_id),
            kind=case.kind,
            skill=case.skill,
            difficulty=case.difficulty,
            text=case.text,
            answer="\n".join(turn.text for turn in case.turns),
            expected_concepts=list(case.expected_concepts),
            parent_question=case.parent.question if case.parent is not None else None,
        )
        for case in inputs.cases
    ]


async def own_sheet(session: AsyncSession, interview: Interview, reviewer_id: UUID) -> Sheet:
    """The person's sheet: what to score, and what they have scored so far."""
    row = await _sheet_of(session, interview.id, reviewer_id)
    if row is None:
        raise NotFound("sheet-not-found", "You haven't started scoring this interview")
    return Sheet(
        row,
        await _questions(session, interview),
        await own_scores(session, interview.id, reviewer_id),
    )


async def submit_sheet(session: AsyncSession, actor: Actor, interview: Interview) -> Sheet:
    """Settles the actor's scores. Every answered question needs at least one dimension."""
    sheet = await own_sheet(session, interview, actor.user_id)
    if sheet.row.submitted_at is not None:
        raise Conflict("already-scored", "Those scores are already submitted")
    if not sheet.questions:
        raise Conflict("nothing-to-score", "No question of this interview was answered")
    if sheet.missing:
        raise Conflict(
            "scores-missing", f"{len(sheet.missing)} answered questions still need a score"
        )
    sheet.row.submitted_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(sheet.row)
    await record(
        session,
        actor,
        "evaluation.scoring_submitted",
        "interview",
        interview.id,
        details={"questions": len(sheet.questions)},
    )
    return sheet


async def cancel_sheet(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    sheet_id: UUID,
    *,
    may_manage: bool,
) -> None:
    """Takes back an open sheet with the scores on it: the scorer their own, and someone who
    manages interviews anyone's. A submitted one stays."""
    row = await session.get(HumanScoreSheet, sheet_id)
    if row is None or row.interview_id != interview.id:
        raise NotFound("sheet-not-found", "No such scoring of this interview")
    if row.reviewer_id != actor.user_id and not may_manage:
        raise NotFound("sheet-not-found", "No such scoring of this interview")
    if row.submitted_at is not None:
        raise Conflict("already-scored", "Submitted scores can't be taken back")
    reviewer = row.reviewer_id
    for score in await own_scores(session, interview.id, reviewer):
        score.dimensions, score.note = {}, ""  # emptied: this table's rows are never deleted
    await session.delete(row)
    await session.flush()
    await record(
        session,
        actor,
        "evaluation.scoring_cancelled",
        "interview",
        interview.id,
        details={"reviewer_id": str(reviewer)},
    )


async def submitted(
    session: AsyncSession, interview_ids: Sequence[UUID] | None = None
) -> list[HumanScoreSheet]:
    statement = select(HumanScoreSheet).where(HumanScoreSheet.submitted_at.is_not(None))
    if interview_ids is not None:
        statement = statement.where(HumanScoreSheet.interview_id.in_(interview_ids))
    return list((await session.scalars(statement.order_by(HumanScoreSheet.id))).all())
