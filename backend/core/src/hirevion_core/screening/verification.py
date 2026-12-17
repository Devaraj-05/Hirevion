"""Recruiters' verifications of an application's requirements and gate skills (C8-37, ADR-0095), and
the eligibility a recruiter sees: what the resume showed, with each verification laid over it.

A verification is kept apart from the screening result, which never changes, so it holds when the
candidate is screened again, until what the requirement checks changes (its key). Setting or
clearing one is audited, works the overall out again, and needs no AI call."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.ids import uuid7
from hirevion_core.models import Application, RequirementVerification, ScreeningResult
from hirevion_core.screening import eligibility

REASON_MAX = 1000


def _verification(row: RequirementVerification) -> eligibility.Verification:
    return eligibility.Verification(
        row.status,
        row.reason,
        None if row.verified_by is None else str(row.verified_by),
        row.updated_at.isoformat(),
    )


async def verifications(
    session: AsyncSession, application_ids: Sequence[UUID] = (), *, job_id: UUID | None = None
) -> dict[UUID, dict[str, eligibility.Verification]]:
    """Each application's verifications, by item key: of the applications given, or of every
    application of `job_id` (an export, however many there are)."""
    out: dict[UUID, dict[str, eligibility.Verification]] = {}
    statement = select(RequirementVerification).execution_options(
        populate_existing=True  # as stored now, after an upsert
    )
    if job_id is not None:
        statement = statement.join(
            Application, Application.id == RequirementVerification.application_id
        ).where(Application.job_id == job_id)
    elif application_ids:
        statement = statement.where(
            RequirementVerification.application_id.in_(list(application_ids))
        )
    else:
        return out
    for row in await session.scalars(statement):
        out.setdefault(row.application_id, {})[row.key] = _verification(row)
    return out


def view(
    result: ScreeningResult | None, found: Mapping[str, eligibility.Verification]
) -> dict[str, Any] | None:
    """The eligibility a recruiter sees for `result`; None when it has none (made before C8-37,
    or no result yet)."""
    return None if result is None else eligibility.effective(result.eligibility, found)


def knockouts(result: ScreeningResult | None, seen: Mapping[str, Any] | None) -> list[str]:
    """The knock-outs to show: the failed gates of the eligibility seen, or what a result made
    before C8-37 recorded."""
    if result is None:
        return []
    return eligibility.knockouts(seen) if seen is not None else list(result.knockouts)


async def _result(session: AsyncSession, application: Application) -> ScreeningResult | None:
    if application.screening_result_id is None:
        return None
    return await session.get(ScreeningResult, application.screening_result_id)


def _no_such_item() -> NotFound:
    return NotFound("requirement-not-found", "This candidate's screening has no such requirement")


async def _item(
    session: AsyncSession, application_id: UUID, key: str
) -> tuple[Application, ScreeningResult, dict[str, Any]]:
    application = await session.get(Application, application_id)
    if application is None:
        raise NotFound("application-not-found", "No such application")
    result = await _result(session, application)
    if result is None:
        raise _no_such_item()
    items = (result.eligibility or {}).get("items") or []
    item = next((item for item in items if item.get("key") == key), None)
    if item is None:
        raise _no_such_item()
    return application, result, item


async def _seen(
    session: AsyncSession, application: Application, result: ScreeningResult
) -> dict[str, Any]:
    found = await verifications(session, [application.id])
    seen = view(result, found.get(application.id, {}))
    if seen is None:  # the item was just found in it
        raise _no_such_item()
    return seen


async def verify(
    session: AsyncSession,
    actor: Actor,
    application_id: UUID,
    key: str,
    status: str,
    reason: str,
) -> dict[str, Any]:
    """Records a recruiter's word on one item, `pass` or `fail`, with why; replaces an earlier
    one. Returns the eligibility the recruiter now sees."""
    if status not in eligibility.VERIFIED:
        raise Invalid("invalid-status", "Verify a requirement as met or not met", field="status")
    reason = reason.strip()
    if not reason:
        raise Invalid("reason-required", "Say why", field="reason")
    if len(reason) > REASON_MAX:
        raise Invalid("too-long", f"Use at most {REASON_MAX} characters", field="reason")
    application, result, item = await _item(session, application_id, key)
    previous = await session.scalar(
        select(RequirementVerification.status).where(
            RequirementVerification.application_id == application.id,
            RequirementVerification.key == key,
        )
    )
    # One per application and key, even when two recruiters verify at the same moment.
    await session.execute(
        insert(RequirementVerification)
        .values(
            id=uuid7(),
            organization_id=application.organization_id,
            application_id=application.id,
            key=key,
            status=status,
            reason=reason,
            verified_by=actor.user_id,
        )
        .on_conflict_do_update(
            index_elements=["organization_id", "application_id", "key"],
            set_={
                "status": status,
                "reason": reason,
                "verified_by": actor.user_id,
                "updated_at": func.now(),
            },
        )
    )
    await record(
        session,
        actor,
        "screening.requirement_verified",
        "application",
        application.id,
        details={
            "job_id": str(application.job_id),
            "key": key,
            "kind": item.get("kind"),
            "label": item.get("label"),
            "assessed": item.get("status"),
            "status": status,
            "previous": previous,
            "reason": reason,
        },
    )
    return await _seen(session, application, result)


async def clear(
    session: AsyncSession, actor: Actor, application_id: UUID, key: str
) -> dict[str, Any]:
    """Removes a recruiter's word on one item, so the resume's stands again. Clearing what
    isn't there changes nothing and isn't recorded."""
    application, result, item = await _item(session, application_id, key)
    removed = await session.scalar(
        delete(RequirementVerification)
        .where(
            RequirementVerification.application_id == application.id,
            RequirementVerification.key == key,
        )
        .returning(RequirementVerification.status)
    )
    if removed is not None:
        await record(
            session,
            actor,
            "screening.requirement_cleared",
            "application",
            application.id,
            details={
                "job_id": str(application.job_id),
                "key": key,
                "kind": item.get("kind"),
                "label": item.get("label"),
                "previous": removed,
            },
        )
    return await _seen(session, application, result)
