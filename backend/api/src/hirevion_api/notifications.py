"""The notification centre (Q115; ADR-0152): what somebody should know, how many of it they
haven't read, and how they want to be told.

Everything here is the signed-in person's own. The web app asks for the count every half minute
(marked as a background read, so an unattended browser is still signed out)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import Notification
from hirevion_core.notifications import preferences, service
from hirevion_core.notifications.kinds import KINDS, allowed
from hirevion_core.notifications.preferences import Choice, Preferences
from hirevion_core.notifications.service import Shown

router = api_router(tags=["notifications"])

Reads = Annotated[Principal, requires("notifications.view")]
Pages = Annotated[PageParams, Depends(page_params)]

NotificationKind = Literal[
    "help_requested",
    "problem_reported",
    "no_time_suits",
    "evaluation_ready",
    "decision_needed",
    "resumes_screened",
    "interview_scheduled",
    "interview_booked",
    "interview_completed",
    "interview_missed",
    "request_received",
    "request_due",
    "email_bounced",
    "connection_failing",
    "budget_warning",
    "new_sign_in",
]
NotificationEmail = Literal["off", "now", "daily"]


class NotificationView(BaseModel):
    id: UUID
    kind: NotificationKind
    count: int = Field(description="How often it happened since it was last read.")
    read: bool
    first_at: datetime
    last_at: datetime
    link: str = Field(description="The page of the web app it is about.")
    job_title: str | None
    interview_reference: str | None = Field(description="Of the latest one, when it is several.")
    candidate_name: str | None = Field(description="Of the latest one, when it is several.")
    details: dict[str, str | int] = Field(
        description="The rest of what it says: `how` an interview ended, `what` stopped working "
        "and its `name`, the `request` made and when an answer is `due`, the `percent` of a "
        "budget, the `browser` and `system` of a sign-in."
    )


class UnreadNotifications(BaseModel):
    count: int = Field(description="No more than 100 are counted.")


class NotificationChange(BaseModel):
    read: bool


class ReadAllNotifications(BaseModel):
    until: datetime = Field(description="When the list was read: what came after it stays unread.")
    kind: NotificationKind | None = None


class NotificationsRead(BaseModel):
    count: int


class NotificationChoice(BaseModel):
    kind: NotificationKind
    in_app: bool
    email: NotificationEmail


class QuietHours(BaseModel):
    start: int = Field(ge=0, le=1439, description="Minutes after midnight.")
    end: int = Field(ge=0, le=1439, description="May be the next morning.")


class NotificationSettingsBody(BaseModel):
    choices: list[NotificationChoice] = Field(max_length=50)
    timezone: str | None = Field(
        default=None, max_length=64, description="Null: the organisation's."
    )
    quiet_hours: QuietHours | None = Field(
        description="No email in these hours, but for what can't wait. Null: at any time."
    )
    daily_at: int = Field(ge=0, le=1439, description="When the daily summary comes.")


class NotificationSettingsView(NotificationSettingsBody):
    used_timezone: str = Field(description="The one times are read in now.")
    urgent: list[NotificationKind] = Field(description="These don't wait for quiet hours to end.")


def _view(shown: Shown) -> NotificationView:
    row = shown.row
    number = shown.interview_number
    return NotificationView(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        count=row.count,
        read=row.read_at is not None,
        first_at=row.first_at,
        last_at=row.last_at,
        link=shown.link,
        job_title=shown.job_title,
        interview_reference=reference(number) if number is not None else None,
        candidate_name=shown.candidate_name,
        details={
            name: value
            for name, value in row.data.items()
            if isinstance(value, str | int) and not name.endswith("_id")
        },
    )


@router.get("/notifications")
async def list_notifications(
    request: Request,
    principal: Reads,
    page: Pages,
    unread: Annotated[bool, Query(description="Only those not read yet.")] = False,
    kind: NotificationKind | None = None,
) -> Page[NotificationView]:
    """What happened, the latest first, as far as the reader may see it now."""
    async with own_tenant(request, principal) as session:
        who = await service.reader(session, principal.user_id)
        rows, next_cursor = await paginate(
            session,
            service.listed(who, unread=unread, kind=kind),
            order_by=(Notification.last_at, Notification.id),
            descending=True,
            params=page,
        )
        shown = await service.described(session, rows)
        return Page(items=[_view(one) for one in shown], next_cursor=next_cursor)


@router.get("/notifications/unread-count")
async def count_unread_notifications(request: Request, principal: Reads) -> UnreadNotifications:
    async with own_tenant(request, principal) as session:
        who = await service.reader(session, principal.user_id)
        return UnreadNotifications(count=await service.unread_count(session, who))


@router.post("/notifications/read-all")
async def read_all_notifications(
    body: ReadAllNotifications, request: Request, principal: Reads
) -> NotificationsRead:
    async with own_tenant(request, principal) as session:
        who = await service.reader(session, principal.user_id)
        count = await service.mark_all(
            session, who, until=body.until, kind=body.kind, now=datetime.now(UTC)
        )
        return NotificationsRead(count=count)


def _settings(found: Preferences, permissions: frozenset[str]) -> NotificationSettingsView:
    kinds = allowed(permissions)
    return NotificationSettingsView(
        choices=[
            NotificationChoice(
                kind=kind,  # type: ignore[arg-type]
                in_app=found.choice(kind).in_app,
                email=found.choice(kind).email,
            )
            for kind in kinds
        ],
        timezone=found.timezone if found.own_timezone else None,
        used_timezone=found.timezone,
        quiet_hours=QuietHours(start=found.quiet[0], end=found.quiet[1]) if found.quiet else None,
        daily_at=found.daily_at,
        urgent=[kind for kind in kinds if KINDS[kind].urgent],  # type: ignore[misc]
    )


@router.get("/notifications/settings")
async def get_notification_settings(request: Request, principal: Reads) -> NotificationSettingsView:
    """How the reader is told of each kind they can be told of."""
    async with own_tenant(request, principal) as session:
        found = await preferences.load(session, principal.organization_id, [principal.user_id])
    return _settings(found[principal.user_id], principal.permissions)


@router.put("/notifications/settings")
async def save_notification_settings(
    body: NotificationSettingsBody, request: Request, principal: Reads
) -> NotificationSettingsView:
    async with own_tenant(request, principal) as session:
        saved = await preferences.save(
            session,
            principal.organization_id,
            principal.user_id,
            choices={one.kind: Choice(one.in_app, one.email) for one in body.choices},
            timezone=body.timezone,
            quiet=(body.quiet_hours.start, body.quiet_hours.end) if body.quiet_hours else None,
            daily_at=body.daily_at,
        )
        await record(
            session,
            principal.actor(request),
            "notifications.settings_changed",
            "user",
            principal.user_id,
        )
    return _settings(saved, principal.permissions)


@router.patch("/notifications/{notification_id}")
async def change_notification(
    notification_id: UUID, body: NotificationChange, request: Request, principal: Reads
) -> NotificationView:
    async with own_tenant(request, principal) as session:
        who = await service.reader(session, principal.user_id)
        row = await service.mark(
            session, who, notification_id, read=body.read, now=datetime.now(UTC)
        )
        [shown] = await service.described(session, [row])
        return _view(shown)


@router.delete("/notifications/{notification_id}", status_code=204)
async def delete_notification(notification_id: UUID, request: Request, principal: Reads) -> None:
    async with own_tenant(request, principal) as session:
        who = await service.reader(session, principal.user_id)
        await service.remove(session, who, notification_id)
