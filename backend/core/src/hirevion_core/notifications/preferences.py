"""How someone wants to be told: in the app, by email at once, once a day or not at all, for each
kind; their quiet hours; and when their daily summary comes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, available_timezones

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid
from hirevion_core.models import NotificationSettings, Organization
from hirevion_core.notifications.kinds import EMAILS, KINDS, Email

QUIET = (21 * 60, 8 * 60)
"""From nine in the evening until eight in the morning, unless they say otherwise."""
DAILY_AT = 9 * 60
GATHER = timedelta(minutes=2)
"""An email waits this long, so that what happens together comes in one."""
AGAIN_AFTER = timedelta(hours=1)
"""More of the same, still unread, is emailed again after this at the earliest."""
_DAY = 24 * 60


@dataclass(frozen=True, slots=True)
class Choice:
    in_app: bool
    email: Email

    @property
    def wanted(self) -> bool:
        return self.in_app or self.email != "off"


@dataclass(frozen=True, slots=True)
class Preferences:
    timezone: str
    quiet: tuple[int, int] | None = QUIET
    daily_at: int = DAILY_AT
    choices: Mapping[str, Choice] = field(default_factory=dict)
    own_timezone: bool = False
    """They chose the time zone; otherwise it is the organisation's."""

    def choice(self, kind: str) -> Choice:
        return self.choices.get(kind) or Choice(True, KINDS[kind].email)

    def is_quiet(self, now: datetime) -> bool:
        if self.quiet is None or self.quiet[0] == self.quiet[1]:
            return False
        start, end = self.quiet
        local = now.astimezone(ZoneInfo(self.timezone))
        minute = local.hour * 60 + local.minute
        return start <= minute < end if start < end else minute >= start or minute < end

    def email_at(self, kind: str, now: datetime) -> datetime | None:
        """When an email about something that happened now goes out, if one does."""
        wanted = self.choice(kind).email
        if wanted == "off":
            return None
        if wanted == "daily":
            return next_at(self.daily_at, now, self.timezone)
        if KINDS[kind].urgent:
            return now
        soon = now + GATHER
        if self.quiet is not None and self.is_quiet(soon):
            return next_at(self.quiet[1], soon, self.timezone)
        return soon


def next_at(minute: int, after: datetime, timezone: str) -> datetime:
    """The next time a clock in that zone shows this minute of the day."""
    zone = ZoneInfo(timezone)
    local = after.astimezone(zone)
    wanted = local.replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0)
    if wanted <= local:
        # By the clock on the wall, so it stays the same time when the clocks change.
        wanted = (wanted.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=zone)
    return wanted.astimezone(UTC)


def _preferences(row: NotificationSettings | None, organization_zone: str) -> Preferences:
    if row is None:
        return Preferences(organization_zone)
    choices = {}
    for kind, value in row.choices.items():
        if kind in KINDS and isinstance(value, dict):
            usual = KINDS[kind].email
            email = value.get("email", usual)
            choices[kind] = Choice(
                value.get("in_app") is not False, email if email in EMAILS else usual
            )
    quiet = (
        (row.quiet_from, row.quiet_until)
        if row.quiet_from is not None and row.quiet_until is not None
        else None
    )
    return Preferences(
        row.timezone or organization_zone,
        quiet,
        row.daily_at,
        choices,
        own_timezone=row.timezone is not None,
    )


async def load(
    session: AsyncSession, organization_id: UUID, user_ids: Sequence[UUID]
) -> dict[UUID, Preferences]:
    zone = await session.scalar(
        select(Organization.timezone).where(Organization.id == organization_id)
    )
    rows = {
        row.user_id: row
        for row in await session.scalars(
            select(NotificationSettings).where(NotificationSettings.user_id.in_(user_ids))
        )
    }
    return {user_id: _preferences(rows.get(user_id), zone or "UTC") for user_id in user_ids}


async def save(
    session: AsyncSession,
    organization_id: UUID,
    user_id: UUID,
    *,
    choices: Mapping[str, Choice],
    timezone: str | None,
    quiet: tuple[int, int] | None,
    daily_at: int,
) -> Preferences:
    """Everything at once, as the page shows it. Kinds left out keep what they had."""
    unknown = sorted(set(choices) - set(KINDS))
    if unknown:
        raise Invalid("unknown-kind", f"Unknown kind of notification: {unknown[0]}", field="kinds")
    if timezone is not None and timezone not in available_timezones():
        raise Invalid("timezone", "Unknown time zone", field="timezone")
    if not all(0 <= minute < _DAY for minute in quiet or ()):
        raise Invalid("time", "Give a time of the day", field="quiet_hours")
    if not 0 <= daily_at < _DAY:
        raise Invalid("time", "Give a time of the day", field="daily_at")
    if quiet is not None and quiet[0] == quiet[1]:
        raise Invalid("quiet-hours", "Quiet hours need a beginning and an end", field="quiet_hours")
    row = await session.get(NotificationSettings, user_id)
    kept: dict[str, Any] = dict(row.choices) if row is not None else {}
    kept.update(
        {kind: {"in_app": choice.in_app, "email": choice.email} for kind, choice in choices.items()}
    )
    values: dict[str, Any] = {
        "choices": kept,
        "timezone": timezone,
        "quiet_from": quiet[0] if quiet else None,
        "quiet_until": quiet[1] if quiet else None,
        "daily_at": daily_at,
        "updated_at": datetime.now(UTC),
    }
    await session.execute(
        insert(NotificationSettings)
        .values(user_id=user_id, organization_id=organization_id, **values)
        .on_conflict_do_update(index_elements=["user_id"], set_=values)
    )
    if row is not None:
        await session.refresh(row)
    return (await load(session, organization_id, [user_id]))[user_id]
