"""How the job went for somebody who was hired (audit Q32, ADR-0133): one choice, which a recruiter
makes some months later and may change or take back. It is only compared with the resume scores,
over many people (`analytics.validity`)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.models import Application, ApplicationOutcome
from hirevion_core.models.reporting import WORK_OUTCOMES


async def outcome_of(session: AsyncSession, application: Application) -> ApplicationOutcome | None:
    return await session.scalar(
        select(ApplicationOutcome).where(ApplicationOutcome.application_id == application.id)
    )


async def record_outcome(
    session: AsyncSession, actor: Actor, application: Application, outcome: str | None
) -> None:
    """Sets, changes or (with None) takes back the outcome. Only somebody selected has one."""
    if outcome is not None and outcome not in WORK_OUTCOMES:
        raise Invalid("invalid-outcome", "Choose how it went", field="outcome")
    row = await outcome_of(session, application)
    before = row.outcome if row is not None else None
    if outcome == before:
        return
    if outcome is None:
        await session.delete(row)
    elif application.hiring_status != "selected":
        raise Conflict("not-selected", "Only somebody who was selected has an outcome")
    elif row is None:
        session.add(
            ApplicationOutcome(
                organization_id=application.organization_id,
                application_id=application.id,
                outcome=outcome,
                recorded_by=actor.user_id,
            )
        )
    else:
        row.outcome, row.recorded_by = outcome, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "application.outcome_recorded",
        "application",
        application.id,
        details={"from": before, "to": outcome},
    )


__all__ = ["outcome_of", "record_outcome"]
