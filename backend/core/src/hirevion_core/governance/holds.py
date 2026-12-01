"""Legal holds (D5-1 SP-22; PRD §84; ADR-0056): a candidate or an interview kept from retention
and erasure until a person releases it. A hold on a candidate covers all their interviews.
Placing and releasing are audited; a released hold stays as a record."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.models import Candidate, Interview, LegalHold
from hirevion_core.models.governance import HOLD_SUBJECTS

REASON_MAX = 1000


@dataclass(frozen=True, slots=True)
class Held:
    """What active holds cover: candidates, and interviews (held directly or via candidate)."""

    candidates: frozenset[UUID]
    interviews: frozenset[UUID]

    def covers_interview(self, interview_id: UUID, candidate_id: UUID) -> bool:
        return interview_id in self.interviews or candidate_id in self.candidates


def _reason(text: str) -> str:
    cleaned = text.strip()
    if not cleaned or len(cleaned) > REASON_MAX:
        raise Invalid("reason", "Give a reason of 1 to 1,000 characters", field="reason")
    return cleaned


async def active(session: AsyncSession) -> Held:
    rows = await session.execute(
        select(LegalHold.subject_type, LegalHold.subject_id).where(LegalHold.released_at.is_(None))
    )
    candidates: set[UUID] = set()
    interviews: set[UUID] = set()
    for subject_type, subject_id in rows:
        (candidates if subject_type == "candidate" else interviews).add(subject_id)
    return Held(frozenset(candidates), frozenset(interviews))


async def candidate_held(session: AsyncSession, candidate_id: UUID) -> bool:
    """Whether the candidate, or any of their interviews, is held."""
    held = await active(session)
    if candidate_id in held.candidates:
        return True
    interviews = (
        await session.scalars(select(Interview.id).where(Interview.candidate_id == candidate_id))
    ).all()
    return any(interview in held.interviews for interview in interviews)


async def place(
    session: AsyncSession,
    actor: Actor,
    *,
    subject_type: str,
    subject_id: UUID,
    reason: str,
) -> LegalHold:
    if subject_type not in HOLD_SUBJECTS:
        raise Invalid("subject-type", "Hold a candidate or an interview", field="subject_type")
    model = Candidate if subject_type == "candidate" else Interview
    if await session.get(model, subject_id) is None:
        raise NotFound(f"{subject_type}-not-found", f"No such {subject_type}")
    existing = await session.scalar(
        select(LegalHold).where(
            LegalHold.subject_type == subject_type,
            LegalHold.subject_id == subject_id,
            LegalHold.released_at.is_(None),
        )
    )
    if existing is not None:
        raise Conflict("already-held", f"That {subject_type} is already held")
    hold = LegalHold(
        organization_id=actor.organization_id,
        subject_type=subject_type,
        subject_id=subject_id,
        reason=_reason(reason),
        placed_by=actor.user_id,
    )
    session.add(hold)
    await session.flush()
    await record(
        session,
        actor,
        "legal_hold.placed",
        subject_type,
        subject_id,
        details={"hold_id": str(hold.id), "reason": hold.reason},
    )
    return hold


async def release(
    session: AsyncSession, actor: Actor, hold_id: UUID, *, reason: str, now: datetime
) -> LegalHold:
    hold = await session.get(LegalHold, hold_id, with_for_update=True)
    if hold is None:
        raise NotFound("hold-not-found", "No such hold")
    if hold.released_at is not None:
        raise Conflict("already-released", "That hold was already released")
    hold.released_at, hold.released_by = now, actor.user_id
    hold.release_reason = _reason(reason)
    await record(
        session,
        actor,
        "legal_hold.released",
        hold.subject_type,
        hold.subject_id,
        details={"hold_id": str(hold.id), "reason": hold.release_reason},
    )
    return hold


async def listing(session: AsyncSession, *, include_released: bool = False) -> Sequence[LegalHold]:
    statement = select(LegalHold).order_by(LegalHold.created_at.desc())
    if not include_released:
        statement = statement.where(LegalHold.released_at.is_(None))
    return (await session.scalars(statement)).all()
