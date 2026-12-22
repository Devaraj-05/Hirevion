"""What a candidate asked that the interviewer couldn't answer (ADR-0109): the recruiter says what
they did about it. Nothing is sent from here: the record is of what the candidate was told, or
that nothing needed to be."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.models import CandidateQuestion, Interview

ANSWER_MAX = 2000


async def handle_question(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    question_id: UUID,
    *,
    status: str,
    answer: str | None,
) -> CandidateQuestion:
    """Marks the question `answered` (with what the candidate was told), `closed` (no reply was
    needed) or `open` again. Saying the same twice changes nothing and is recorded once."""
    row = await session.get(CandidateQuestion, question_id, with_for_update=True)
    if row is None or row.interview_id != interview.id:
        raise NotFound("candidate-question-not-found", "That question isn't in this interview")
    told = (answer or "").strip()
    if len(told) > ANSWER_MAX:
        raise Invalid("text-too-long", f"At most {ANSWER_MAX} characters", field="answer")
    if status == "answered" and not told:
        raise Invalid("answer-required", "Say what the candidate was told", field="answer")
    kept = told if status == "answered" else None
    if (row.status, row.answer) == (status, kept):
        return row
    before = row.status
    row.status, row.answer = status, kept
    row.handled_by = None if status == "open" else actor.user_id
    row.handled_at = None if status == "open" else datetime.now(UTC)
    await session.flush()
    await record(
        session,
        actor,
        "interview.candidate_question_handled",
        "interview",
        interview.id,
        details={"question_id": str(row.id), "from": before, "to": status},
    )
    return row
