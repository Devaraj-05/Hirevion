"""Writing notifications down, and reading them.

- **Only people who may see the thing are told,** by their permissions and their scope (ADR-0014)
  at that moment; and the same is checked again each time the list, the count or an email is made.
  Someone who loses a job's access loses what they were told about it.
- **Nothing personal is stored:** a notification holds ids. Names are looked up when it is read.
- **Repeats are counted, not repeated,** while the first is unread: "12 resumes screened".
- **Telling someone never undoes what happened.** It is written in the change's own transaction,
  behind a savepoint: when it fails, that is logged and the change stands."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    delete,
    exists,
    false,
    func,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import NotFound
from hirevion_core.access.scope import (
    ResourceScope,
    interview_scope_clause,
    job_scope_clause,
    resource_scope,
    reviewed_clause,
)
from hirevion_core.identity.grants import load_grants
from hirevion_core.ids import uuid7
from hirevion_core.models import (
    Application,
    Candidate,
    Interview,
    Job,
    Notification,
    User,
)
from hirevion_core.notifications import preferences
from hirevion_core.notifications.kinds import KINDS, allowed
from hirevion_core.notifications.preferences import AGAIN_AFTER, Preferences

log = logging.getLogger(__name__)

COUNTED_TO = 100
"""The bell shows "99+" from here."""
READ_DAYS, UNREAD_DAYS = 30, 90
"""How long a notification is kept, once read and at the most."""


@dataclass(frozen=True, slots=True)
class About:
    """What a notification is about."""

    job_id: UUID | None = None
    interview_id: UUID | None = None
    candidate_id: UUID | None = None
    data: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Reader:
    """Someone, with what they may see."""

    user_id: UUID
    permissions: frozenset[str]
    scope: ResourceScope


@dataclass(frozen=True, slots=True)
class Shown:
    """A notification as its reader sees it now."""

    row: Notification
    job_title: str | None
    interview_number: int | None
    candidate_name: str | None

    @property
    def link(self) -> str:
        """The page of the web app to go to."""
        row, data = self.row, self.row.data
        job = f"/jobs/{row.job_id}" if row.job_id else "/jobs"
        match row.kind:
            case "help_requested":
                return f"/interviews?help={data.get('help_id', '')}"
            case "problem_reported":
                return f"/interviews?technical={row.interview_id or ''}"
            case "resumes_screened":
                return f"{job}?tab=ranking"
            case "evaluation_ready" if row.count == 1 and row.job_id and row.interview_id:
                return f"/evaluation?job={row.job_id}&interview={row.interview_id}"
            case "evaluation_ready" | "decision_needed":
                return f"/evaluation?job={row.job_id}" if row.job_id else "/evaluation"
            case (
                "no_time_suits"
                | "interview_scheduled"
                | "interview_booked"
                | "interview_completed"
                | "interview_missed"
            ):
                return f"{job}?tab=interviews" if row.job_id else "/interviews"
            case "request_received" | "request_due":
                return "/requests"
            case "email_bounced":
                application = data.get("application_id")
                return f"{job}?tab=ranking&candidate={application}" if application else job
            case "connection_failing":
                return (
                    "/settings/webhooks"
                    if data.get("what") == "webhook"
                    else "/settings/integrations"
                )
            case "budget_warning":
                return "/settings/usage"
            case "new_sign_in":
                return "/account"
        return "/"


async def reader(session: AsyncSession, user_id: UUID) -> Reader:
    grants = await load_grants(session, user_id)
    return Reader(user_id, frozenset(grants.permissions), await resource_scope(session, user_id))


def _interviews(who: Reader) -> ColumnElement[bool]:
    """The interviews they reach: an interviewer only those they review, as everywhere else."""
    reached, reviewed = interview_scope_clause(who.scope), reviewed_clause(who.user_id)
    if "candidates.view" in who.permissions:
        return or_(reached, reviewed)
    return and_(reached, reviewed)


def visible(who: Reader) -> ColumnElement[bool]:
    """Their own notifications about things they may (still) see."""
    interview = exists().where(Interview.id == Notification.interview_id, _interviews(who))
    job = exists().where(Job.id == Notification.job_id, job_scope_clause(who.scope))
    applied = (
        select(Application.id)
        .join(Job, Job.id == Application.job_id)
        .where(Application.candidate_id == Notification.candidate_id, job_scope_clause(who.scope))
        .exists()
    )
    return and_(
        Notification.user_id == who.user_id,
        Notification.kind.in_(allowed(who.permissions)),
        or_(Notification.interview_id.is_(None), interview),
        or_(Notification.interview_id.is_not(None), Notification.job_id.is_(None), job),
        or_(
            Notification.interview_id.is_not(None),
            Notification.job_id.is_not(None),
            Notification.candidate_id.is_(None),
            true() if who.scope.organization_wide else false(),
            applied,
        ),
    )


async def _may_see(session: AsyncSession, who: Reader, kind: str, about: About) -> bool:
    """The same question before there is a row to ask it of."""
    if kind not in allowed(who.permissions):
        return False
    if about.interview_id is not None:
        found = select(Interview.id).where(Interview.id == about.interview_id, _interviews(who))
    elif about.job_id is not None:
        found = select(Job.id).where(Job.id == about.job_id, job_scope_clause(who.scope))
    elif about.candidate_id is not None and not who.scope.organization_wide:
        found = (
            select(Application.id)
            .join(Job, Job.id == Application.job_id)
            .where(Application.candidate_id == about.candidate_id, job_scope_clause(who.scope))
        )
    else:
        return True
    return await session.scalar(found.limit(1)) is not None


# Writing


async def notify(
    session: AsyncSession,
    organization_id: UUID,
    kind: str,
    to: Iterable[UUID | None],
    about: About,
    *,
    group: str,
    by: UUID | None = None,
    count: int | None = None,
    not_since: datetime | None = None,
    own_email: bool = False,
    now: datetime | None = None,
) -> set[UUID]:
    """Tells each of `to` who may see it and wants to know, except `by`, who did it.

    `group` is what counts as the same thing again. `count` sets how many there are instead of
    adding one. With `not_since`, whoever was told of this group after that moment isn't again.
    `own_email`: the caller has an email of its own for this kind; the answer is who should get
    that now. The others hear by the ways they chose."""
    ids = sorted({user_id for user_id in to if user_id is not None and user_id != by})
    if not ids:
        return set()
    # The caller's own changes first: what fails there is theirs to handle.
    await session.flush()
    try:
        async with session.begin_nested():
            return await _notify(
                session,
                organization_id,
                kind,
                ids,
                about,
                group=group,
                count=count,
                not_since=not_since,
                own_email=own_email,
                now=now or datetime.now(UTC),
            )
    except Exception:
        log.exception("Nobody could be told of %s (%s)", kind, group)
        return set(ids) if own_email else set()


async def _notify(
    session: AsyncSession,
    organization_id: UUID,
    kind: str,
    ids: list[UUID],
    about: About,
    *,
    group: str,
    count: int | None,
    not_since: datetime | None,
    own_email: bool,
    now: datetime,
) -> set[UUID]:
    wanted = await preferences.load(session, organization_id, ids)
    ids = [user_id for user_id in ids if wanted[user_id].choice(kind).wanted]
    if not_since is not None and ids:
        told = set(
            await session.scalars(
                select(Notification.user_id).where(
                    Notification.user_id.in_(ids),
                    Notification.kind == kind,
                    Notification.group_key == group,
                    Notification.last_at > not_since,
                )
            )
        )
        ids = [user_id for user_id in ids if user_id not in told]
    if not ids:
        return set()
    email_now: set[UUID] = set()

    def due(user_id: UUID, emailed_at: datetime | None = None) -> datetime | None:
        """When the centre's own email goes; none when the caller sends one now."""
        likes = wanted[user_id]
        at = likes.email_at(kind, now)
        if at is None:
            return None
        if own_email and likes.choice(kind).email == "now" and not _held(likes, kind, now):
            email_now.add(user_id)
            return None
        return at if emailed_at is None else max(at, emailed_at + AGAIN_AFTER)

    values: dict[str, Any] = {
        "job_id": about.job_id,
        "interview_id": about.interview_id,
        "candidate_id": about.candidate_id,
        "data": dict(about.data or {}),
        "last_at": now,
    }
    # In the order of the users, so that two changes telling the same people never block each other.
    unread = await session.scalars(
        select(Notification)
        .where(
            Notification.user_id.in_(ids),
            Notification.kind == kind,
            Notification.group_key == group,
            Notification.read_at.is_(None),
        )
        .order_by(Notification.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    repeated: set[UUID] = set()
    for row in unread:
        repeated.add(row.user_id)
        row.count = count if count is not None else row.count + 1
        for name, value in values.items():
            setattr(row, name, value)
        row.in_app = wanted[row.user_id].choice(kind).in_app
        # An email that is already on its way takes this along.
        if row.email_due_at is None:
            row.email_due_at = due(row.user_id, row.emailed_at)
    await session.flush()
    for user_id in ids:
        if user_id in repeated:
            continue
        status = await session.scalar(select(User.status).where(User.id == user_id))
        if status != "active" or not await _may_see(
            session, await reader(session, user_id), kind, about
        ):
            continue
        row_values = {
            **values,
            "in_app": wanted[user_id].choice(kind).in_app,
            "email_due_at": due(user_id),
        }
        fresh = insert(Notification).values(
            id=uuid7(),
            organization_id=organization_id,
            user_id=user_id,
            kind=kind,
            group_key=group,
            count=count or 1,
            first_at=now,
            **row_values,
        )
        await session.execute(
            fresh.on_conflict_do_update(
                index_elements=["user_id", "kind", "group_key"],
                index_where=Notification.read_at.is_(None),
                set_={
                    **values,
                    "count": count if count is not None else Notification.count + 1,
                },
            )
        )
    return email_now


def _held(likes: Preferences, kind: str, now: datetime) -> bool:
    return not KINDS[kind].urgent and likes.is_quiet(now)


# Reading


def listed(who: Reader, *, unread: bool = False, kind: str | None = None) -> Select[Notification]:
    """What the notification centre lists. The caller orders and pages it."""
    chosen = select(Notification).where(visible(who), Notification.in_app)
    if unread:
        chosen = chosen.where(Notification.read_at.is_(None))
    if kind is not None:
        chosen = chosen.where(Notification.kind == kind)
    return chosen


async def described(session: AsyncSession, rows: Iterable[Notification]) -> list[Shown]:
    found = list(rows)
    names = (
        select(Notification.id, Job.title, Interview.number, Candidate.name)
        .outerjoin(Interview, Interview.id == Notification.interview_id)
        .outerjoin(Job, Job.id == func.coalesce(Notification.job_id, Interview.job_id))
        .outerjoin(
            Candidate,
            Candidate.id == func.coalesce(Notification.candidate_id, Interview.candidate_id),
        )
        .where(Notification.id.in_([row.id for row in found]))
    )
    by_id = {row[0]: row for row in await session.execute(names)} if found else {}
    return [Shown(row, *by_id[row.id][1:]) for row in found if row.id in by_id]


async def unread_count(session: AsyncSession, who: Reader) -> int:
    """How many the bell shows, counted no further than it needs."""
    some = listed(who, unread=True).with_only_columns(Notification.id).limit(COUNTED_TO)
    return await session.scalar(select(func.count()).select_from(some.subquery())) or 0


async def _own(session: AsyncSession, who: Reader, notification_id: UUID) -> Notification:
    row = await session.scalar(listed(who).where(Notification.id == notification_id))
    if row is None:
        raise NotFound("notification-not-found", "No such notification")
    return row


async def mark(
    session: AsyncSession, who: Reader, notification_id: UUID, *, read: bool, now: datetime
) -> Notification:
    row = await _own(session, who, notification_id)
    if read and row.read_at is None:
        row.read_at, row.email_due_at = now, None
    elif not read and row.read_at is not None:
        newer = await session.scalar(
            select(Notification.id).where(
                Notification.user_id == who.user_id,
                Notification.kind == row.kind,
                Notification.group_key == row.group_key,
                Notification.read_at.is_(None),
            )
        )
        # The same thing again is unread already: that one stands for both.
        if newer is None:
            row.read_at = None
    await session.flush()
    return row


async def mark_all(
    session: AsyncSession, who: Reader, *, until: datetime, kind: str | None, now: datetime
) -> int:
    """Everything they could see at `until`, so what came while they read stays unread."""
    seen = listed(who, unread=True, kind=kind).where(Notification.last_at <= until)
    done = await session.scalars(
        update(Notification)
        .where(Notification.id.in_(seen.with_only_columns(Notification.id)))
        .values(read_at=now, email_due_at=None)
        .returning(Notification.id)
        .execution_options(synchronize_session=False)
    )
    return len(done.all())


async def remove(session: AsyncSession, who: Reader, notification_id: UUID) -> None:
    await session.delete(await _own(session, who, notification_id))
    await session.flush()


async def forget_old(session: AsyncSession, now: datetime) -> int:
    """Deletes what is past keeping (the retention sweep calls it)."""
    gone = await session.scalars(
        delete(Notification)
        .where(
            or_(
                Notification.read_at < now - timedelta(days=READ_DAYS),
                Notification.last_at < now - timedelta(days=UNREAD_DAYS),
            )
        )
        .returning(Notification.id)
    )
    return len(gone.all())
