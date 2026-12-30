"""The events, and `announce()`, which writes one down for every address that wants it.

`announce` runs in the transaction of the change it tells about, so an event goes out exactly when
the change is kept. An organisation without an address for the event stores nothing. What is sent
holds ids, states and times, never a name, an address, an answer or a score: the receiver reads
those through the public API with a key that may (docs/api/webhooks.md)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ids import uuid7
from hirevion_core.models import Application, Interview, WebhookDelivery, WebhookEndpoint
from hirevion_core.notifications.events import happened

EVENTS: tuple[str, ...] = (
    "candidate.created",
    "application.created",
    "application.status_changed",
    "screening.completed",
    "candidate.shortlisted",
    "candidate.selected",
    "candidate.rejected",
    "interview.created",
    "interview.scheduled",
    "interview.started",
    "interview.completed",
    "interview.abandoned",
    "interview.cancelled",
    "interview.expired",
    "evaluation.completed",
    "report.ready",
)
"""PRD §77's nine, and what a hiring system needs around them. In the order they happen."""
TEST_EVENT = "webhook.test"
# What a change of an application's hiring status is called, besides `application.status_changed`.
STATUS_EVENTS = {
    "shortlisted": "candidate.shortlisted",
    "selected": "candidate.selected",
    "rejected": "candidate.rejected",
}


def envelope(event: str, data: Mapping[str, Any], *, now: datetime) -> dict[str, Any]:
    """The body: what happened, when, and the ids it is about."""
    return {"type": event, "timestamp": now.isoformat(), "data": dict(data)}


async def announce(
    session: AsyncSession,
    organization_id: UUID,
    event: str,
    data: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> int:
    """How many addresses will be told. The organisation's people are told by the same call
    (ADR-0152), as far as it concerns them."""
    if event not in EVENTS:
        raise ValueError(f"not a webhook event: {event!r}")
    await happened(session, organization_id, event, data, now=now)
    wanted = (
        await session.scalars(
            select(WebhookEndpoint.id).where(
                WebhookEndpoint.organization_id == organization_id,
                WebhookEndpoint.enabled,
                WebhookEndpoint.events.contains([event]),
            )
        )
    ).all()
    if not wanted:
        return 0
    moment = now or datetime.now(UTC)
    event_id, payload = uuid7(), envelope(event, data, now=moment)
    session.add_all(
        WebhookDelivery(
            organization_id=organization_id,
            endpoint_id=endpoint_id,
            event_id=event_id,
            event=event,
            payload=payload,
            next_attempt_at=moment,
        )
        for endpoint_id in wanted
    )
    await session.flush()
    return len(wanted)


def application_data(application: Application) -> dict[str, Any]:
    return {
        "application_id": str(application.id),
        "candidate_id": str(application.candidate_id),
        "job_id": str(application.job_id),
    }


def interview_data(interview: Interview) -> dict[str, Any]:
    return {
        "interview_id": str(interview.id),
        "application_id": str(interview.application_id),
        "candidate_id": str(interview.candidate_id),
        "job_id": str(interview.job_id),
        "status": interview.status,
    }


async def announce_scheduled(session: AsyncSession, interview: Interview) -> None:
    """The interview has a time, or a new one."""
    await announce(
        session,
        interview.organization_id,
        "interview.scheduled",
        {
            **interview_data(interview),
            "starts_at": interview.starts_at.isoformat(),
            "expires_at": interview.expires_at.isoformat(),
        },
    )
