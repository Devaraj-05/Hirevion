"""An organisation's monthly AI budget: what is spent, when it stops new work and who is told
(C9, audit Q159; ADR-0138).

Everything counts: language models, embeddings, page reading, and the interviews' own calls and
speech. A call nobody has a price for counts at the dearest rates in the price book. Reaching the
limit stops new AI work, which waits and goes on by itself once there is budget again. It never
stops an interview that is running: its calls (`LIVE_PURPOSES`) and its speech go on, and count.

The administrators get an email at half of the budget, at the share they chose (80%) and when it
is spent: once each for a month and a budget, so raising the budget warns anew."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai.settings import AiSettings
from hirevion_core.models import (
    AiBudgetNotice,
    AiInvocation,
    OrganizationSettings,
    Quota,
    Role,
    User,
    UserRole,
)

log = logging.getLogger(__name__)

AI_COST_METER = "ai.cost.usd"
LIVE_PURPOSES = frozenset({"interview.analyze", "interview.follow_up"})
"""What the interviewer asks an AI while the candidate is speaking with it."""
DEFAULT_ALERT_PERCENT = 80
HALF, SPENT = 50, 100
ADMINS_TOLD = 10

COUNTED = func.coalesce(AiInvocation.cost_usd, AiInvocation.assumed_usd, 0)
"""What a call counts for: its cost, or the careful guess for one without a price."""


def month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True, slots=True)
class Budget:
    limit: Decimal
    set_by_platform: bool
    spent: Decimal

    @property
    def is_spent(self) -> bool:
        return self.spent >= self.limit

    @property
    def percent(self) -> Decimal:
        """The share used; a budget of nothing is all used."""
        return self.spent * 100 / self.limit if self.limit > 0 else Decimal(100)


async def this_month(
    session: AsyncSession, organization_id: UUID, settings: AiSettings, now: datetime
) -> Budget:
    limit = await session.scalar(
        select(Quota.limit_value).where(
            Quota.organization_id == organization_id,
            Quota.meter == AI_COST_METER,
            Quota.period == "month",
        )
    )
    spent = await session.scalar(
        select(func.coalesce(func.sum(COUNTED), 0)).where(
            AiInvocation.organization_id == organization_id,
            AiInvocation.occurred_at >= month_start(now),
        )
    )
    return Budget(
        limit=settings.monthly_budget_usd if limit is None else Decimal(limit),
        set_by_platform=limit is not None,
        spent=Decimal(spent or 0),
    )


async def alert_percent(session: AsyncSession, organization_id: UUID) -> int:
    row = await session.get(OrganizationSettings, organization_id)
    value: Any = (row.ai if row is not None else {}).get("budget_alert_percent")
    return (
        value if isinstance(value, int) and not isinstance(value, bool) else DEFAULT_ALERT_PERCENT
    )


async def warn(
    session: AsyncSession, organization_id: UUID, budget: Budget, now: datetime
) -> int | None:
    """Tells the administrators of the highest share just reached; the share, or None when there
    is nothing new. Two callers at once can't both send it: the notice's key is the guard."""
    if budget.percent < HALF:
        return None
    chosen = await alert_percent(session, organization_id)
    reached = [share for share in sorted({HALF, chosen, SPENT}) if budget.percent >= share]
    month = month_start(now).date()
    new: list[int] = (
        list(
            (
                await session.scalars(
                    pg_insert(AiBudgetNotice)
                    .values(
                        [
                            {
                                "organization_id": organization_id,
                                "month": month,
                                "percent": share,
                                "budget_usd": budget.limit,
                                "spent_usd": budget.spent,
                            }
                            for share in reached
                        ]
                    )
                    .on_conflict_do_nothing()
                    .returning(AiBudgetNotice.percent)
                )
            ).all()
        )
        if reached
        else []
    )
    if not new:
        return None
    share = max(new)
    await _tell(session, organization_id, budget, share, month)
    return share


async def _tell(
    session: AsyncSession, organization_id: UUID, budget: Budget, share: int, month: date
) -> None:
    # Here, not above: the mail knows brands and settings, which know the AI layer.
    from hirevion_core.mail.sender import queue_mail
    from hirevion_core.mail.settings import load_mail_settings
    from hirevion_core.notifications.events import budget_warning

    people = (
        await session.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "org_admin", User.status == "active")
            .order_by(User.created_at)
            .limit(ADMINS_TOLD)
        )
    ).all()
    if not people:
        log.warning(
            "The AI budget of organisation %s is %d%% used: nobody to tell", organization_id, share
        )
    mail = load_mail_settings()
    told = await budget_warning(session, organization_id, share, [user.id for user in people])
    for person in {user.id: user for user in people if user.id in told}.values():
        await queue_mail(
            session,
            organization_id=organization_id,
            template="ai_budget",
            to=person.email,
            locale=person.locale,
            context={
                "name": person.name,
                "percent": str(share),
                "spent": f"{budget.spent:.2f}",
                "budget": f"{budget.limit:.2f}",
                "month": month.strftime("%B %Y"),
                "link": f"{mail.web_origin.rstrip('/')}/settings/usage",
            },
            settings=mail,
        )
