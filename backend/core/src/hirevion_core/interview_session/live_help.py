"""Live help (ADR-0116, product audit Q69): a candidate asks a person for help, before, during or
after the interview, and the hiring team is told at once.

One conversation per request, one open at a time. The team sees it in the web app on every page
and by email; the candidate sees whether someone has seen it, what they wrote, and, when nobody
answers in time, who else to write to. A running interview waits meanwhile (`engine.waiting`).

It is support, not part of the interview: nothing here reaches a score, a report or the
proctoring, and the interview's history says only that help was asked for and how long it took.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import AccessError, Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope, interview_scope_clause, resource_scope
from hirevion_core.engine.state import InterviewState
from hirevion_core.identity.grants import load_grants
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews import assignment
from hirevion_core.interviews.lifecycle import By, record_event, reference
from hirevion_core.locales import resolve_locale
from hirevion_core.mail.sender import queue_mail
from hirevion_core.models import (
    Candidate,
    HelpMessage,
    HelpRequest,
    Interview,
    InterviewSession,
    Job,
    Organization,
    Role,
    User,
    UserRole,
)
from hirevion_core.models.help import HELP_REASONS
from hirevion_core.notifications.events import help_requested
from hirevion_core.settings import repo_env_file
from hirevion_core.texts.service import text_candidate

log = logging.getLogger(__name__)

TEXT_MAX = 1000
MESSAGES_MAX = 100
LISTED_FOR = timedelta(days=3)
"""How long a request nobody closed stays on every page; its interview's page keeps it."""
ADMINS_TOLD = 3
HELPS = "interviews.manage"
"""The permission of those who are told, and may answer."""

Status = Literal["waiting", "seen", "answered", "closed"]
When = Literal["before", "during", "after"]
_WHEN: dict[str, When] = {
    "scheduled": "before",
    "invited": "before",
    "in_progress": "during",
    "interrupted": "during",
}


class HelpSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_HELP_", extra="ignore", env_ignore_empty=True)

    answer_seconds: int = 120
    """After this long without an answer the candidate is also given the support address."""


def load_help_settings() -> HelpSettings:
    return HelpSettings(_env_file=repo_env_file())  # type: ignore[call-arg]


@dataclass(frozen=True, slots=True)
class Message:
    row: HelpMessage
    author: str | None
    """The name of the person of the team who wrote it."""


@dataclass(frozen=True, slots=True)
class Conversation:
    request: HelpRequest
    messages: list[Message]
    waiting_until: datetime | None
    """Until when, at most, the interview waits; None when it isn't waiting."""

    @property
    def status(self) -> Status:
        return status_of(self.request)


@dataclass(frozen=True, slots=True)
class Waiting:
    """A request someone should look at, as every page of the web app shows it."""

    request: HelpRequest
    interview: Interview
    candidate: str
    job: str
    last_from: str
    waiting_until: datetime | None


def status_of(request: HelpRequest) -> Status:
    if request.closed_at is not None:
        return "closed"
    if request.answered_at is not None:
        return "answered"
    return "seen" if request.seen_at is not None else "waiting"


def asked_when(request: HelpRequest) -> When:
    return _WHEN.get(request.interview_status, "after")


def overdue(request: HelpRequest, now: datetime, settings: HelpSettings) -> bool:
    """Nobody has answered in time: the candidate is shown who else to write to."""
    if request.closed_at is not None or request.answered_at is not None:
        return False
    return now - request.created_at >= timedelta(seconds=settings.answer_seconds)


def _written(text: str | None, *, required: bool) -> str | None:
    written = (text or "").strip()
    if len(written) > TEXT_MAX:
        raise Invalid("text-too-long", f"At most {TEXT_MAX} characters", field="text")
    if required and not written:
        raise Invalid("text-required", "Write a message", field="text")
    return written or None


async def _open_of(session: AsyncSession, interview_id: UUID) -> HelpRequest | None:
    return await session.scalar(
        select(HelpRequest).where(
            HelpRequest.interview_id == interview_id, HelpRequest.closed_at.is_(None)
        )
    )


# The candidate.


async def ask(
    session: AsyncSession,
    interview: Interview,
    *,
    reason: str,
    note: str | None,
    by: By,
    settings: IdentitySettings,
    now: datetime,
) -> tuple[HelpRequest, bool]:
    """The candidate's request, with whether it is a new one: while one is open, asking again
    adds the note to it (a double click never tells the team twice)."""
    if reason not in HELP_REASONS:
        raise Invalid("invalid-reason", "Choose one of the reasons", field="reason")
    written = _written(note, required=False)
    request = await _open_of(session, interview.id)
    if request is None:
        request = HelpRequest(
            organization_id=interview.organization_id,
            interview_id=interview.id,
            created_at=now,
            reason=reason,
            interview_status=interview.status,
            paused=False,
        )
        try:
            async with session.begin_nested():
                session.add(request)
                await session.flush()
        except IntegrityError:
            other = await _open_of(session, interview.id)  # asked twice at the same moment
            if other is None:
                raise
            request = other
        else:
            if written:
                await _add(session, request, "candidate", written, None, now)
            await record_event(
                session,
                interview,
                "help.requested",
                by,
                from_status=interview.status,
                details={"request_id": str(request.id), "reason": reason},
            )
            await _tell(session, interview, request, settings)
            return request, True
    if written:
        await _add(session, request, "candidate", written, None, now)
    return request, False


async def waited(session: AsyncSession, request_id: UUID) -> None:
    """The interview waits for this request."""
    request = await session.get(HelpRequest, request_id, with_for_update=True)
    if request is not None:
        request.paused = True
        await session.flush()


async def candidate_view(session: AsyncSession, interview: Interview) -> Conversation | None:
    """The candidate's latest request, open or closed."""
    request = await session.scalar(
        select(HelpRequest)
        .where(HelpRequest.interview_id == interview.id)
        .order_by(HelpRequest.created_at.desc(), HelpRequest.id.desc())
        .limit(1)
    )
    return await _conversation(session, request) if request is not None else None


async def candidate_writes(
    session: AsyncSession, interview: Interview, text: str, *, now: datetime
) -> HelpRequest:
    request = await _open_of(session, interview.id)
    if request is None:
        raise Conflict("help-closed", "That request for help is closed; ask again")
    await _add(session, request, "candidate", _written(text, required=True) or "", None, now)
    return request


async def candidate_closes(
    session: AsyncSession, interview: Interview, *, by: By, now: datetime
) -> None:
    """They don't need help any more. Nothing when nothing is open."""
    request = await _open_of(session, interview.id)
    if request is not None:
        await _close(session, interview, request, "candidate", by, now)


# The hiring team.


async def waiting_requests(
    session: AsyncSession, scope: ResourceScope, *, now: datetime, limit: int = 20
) -> list[Waiting]:
    """The requests that wait for this person or their colleagues, oldest first: nobody has
    looked at them yet, or the candidate wrote last."""
    last = (
        select(HelpMessage.sender)
        .where(HelpMessage.request_id == HelpRequest.id)
        .order_by(HelpMessage.created_at.desc(), HelpMessage.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    sender = func.coalesce(last, "candidate")
    rows = await session.execute(
        select(HelpRequest, Interview, Candidate.name, Job.title, sender, InterviewSession.state)
        .join(Interview, Interview.id == HelpRequest.interview_id)
        .join(Candidate, Candidate.id == Interview.candidate_id)
        .join(Job, Job.id == Interview.job_id)
        .outerjoin(InterviewSession, InterviewSession.interview_id == Interview.id)
        .where(
            HelpRequest.closed_at.is_(None),
            HelpRequest.created_at > now - LISTED_FOR,
            sender == "candidate",
            interview_scope_clause(scope),
        )
        .order_by(HelpRequest.created_at, HelpRequest.id)
        .limit(limit)
    )
    return [
        Waiting(request, interview, name, title, who, _waits(state))
        for request, interview, name, title, who, state in rows
    ]


async def get_request(
    session: AsyncSession, request_id: UUID, scope: ResourceScope, *, lock: bool = False
) -> tuple[HelpRequest, Interview]:
    """The request and its interview, for someone who reaches that interview."""
    request = await session.get(HelpRequest, request_id, with_for_update=lock or None)
    if request is None:
        raise NotFound("help-request-not-found", "No such request for help")
    try:
        interview = await assignment.get_interview(session, request.interview_id, scope)
    except NotFound as error:
        raise NotFound("help-request-not-found", "No such request for help") from error
    return request, interview


async def conversation(session: AsyncSession, request: HelpRequest) -> Conversation:
    return await _conversation(session, request)


async def of_interview(session: AsyncSession, interview: Interview) -> list[Conversation]:
    """Every request of an interview, newest first."""
    rows = await session.scalars(
        select(HelpRequest)
        .where(HelpRequest.interview_id == interview.id)
        .order_by(HelpRequest.created_at.desc(), HelpRequest.id.desc())
        .limit(50)
    )
    return [await _conversation(session, request) for request in rows.all()]


async def see(session: AsyncSession, actor: Actor, request: HelpRequest, *, now: datetime) -> None:
    """The candidate is told that someone is looking at it."""
    if request.seen_at is not None or request.closed_at is not None:
        return
    request.seen_at, request.seen_by = now, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "interview.help_seen",
        "interview",
        request.interview_id,
        details={"request_id": str(request.id)},
    )


async def reply(
    session: AsyncSession, actor: Actor, request: HelpRequest, text: str, *, now: datetime
) -> None:
    if request.closed_at is not None:
        raise Conflict("help-closed", "This request is closed")
    written = _written(text, required=True) or ""
    await see(session, actor, request, now=now)
    await _add(session, request, "team", written, actor.user_id, now)
    if request.answered_at is None:
        request.answered_at = now
        await _text(session, request, now)
    await session.flush()
    await record(
        session,
        actor,
        "interview.help_replied",
        "interview",
        request.interview_id,
        details={"request_id": str(request.id), "characters": len(written)},
    )


async def _text(session: AsyncSession, request: HelpRequest, now: datetime) -> None:
    """They may have walked away from the computer: a text says that somebody answered, not what
    (ADR-0153). Once for each request."""
    interview = await session.get_one(Interview, request.interview_id)
    await text_candidate(
        session,
        interview.organization_id,
        interview.candidate_id,
        "help_answered",
        {},
        locale=resolve_locale(interview.locale),
        timezone=interview.timezone,
        application_id=interview.application_id,
        interview_id=interview.id,
        useless_after=now + timedelta(hours=1),
        now=now,
    )


async def close(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    request: HelpRequest,
    *,
    now: datetime,
) -> None:
    if request.closed_at is None:
        await see(session, actor, request, now=now)
        await _close(session, interview, request, "team", By.user(actor), now)


# Shared.


def _waits(state: dict[str, object] | None) -> datetime | None:
    if not state or not state.get("help"):
        return None
    waiting = InterviewState.from_json(state).help
    return waiting.until if waiting is not None else None


async def _conversation(session: AsyncSession, request: HelpRequest) -> Conversation:
    rows = await session.execute(
        select(HelpMessage, User.name)
        .outerjoin(User, User.id == HelpMessage.user_id)
        .where(HelpMessage.request_id == request.id)
        .order_by(HelpMessage.created_at, HelpMessage.id)
        .limit(MESSAGES_MAX)
    )
    state = await session.scalar(
        select(InterviewSession.state).where(InterviewSession.interview_id == request.interview_id)
    )
    return Conversation(
        request, [Message(message, author) for message, author in rows], _waits(state)
    )


async def _add(
    session: AsyncSession,
    request: HelpRequest,
    sender: Literal["candidate", "team"],
    text: str,
    user_id: UUID | None,
    now: datetime,
) -> None:
    written = await session.scalar(
        select(func.count()).select_from(HelpMessage).where(HelpMessage.request_id == request.id)
    )
    if (written or 0) >= MESSAGES_MAX:
        raise Conflict("help-too-long", "This conversation is too long; close it and ask again")
    session.add(
        HelpMessage(
            organization_id=request.organization_id,
            request_id=request.id,
            interview_id=request.interview_id,
            created_at=now,
            sender=sender,
            user_id=user_id,
            text=text,
        )
    )
    await session.flush()


async def _close(
    session: AsyncSession,
    interview: Interview,
    request: HelpRequest,
    side: Literal["candidate", "team"],
    by: By,
    now: datetime,
) -> None:
    request.closed_at, request.closed_by = now, side
    await session.flush()
    await record_event(
        session,
        interview,
        "help.closed",
        by,
        from_status=interview.status,
        details={
            "request_id": str(request.id),
            "by": side,
            "answered": request.answered_at is not None,
        },
    )


async def _may_help(session: AsyncSession, user: User, interview: Interview) -> bool:
    if user.status != "active" or HELPS not in (await load_grants(session, user.id)).permissions:
        return False
    try:
        await assignment.get_interview(
            session, interview.id, await resource_scope(session, user.id)
        )
    except AccessError:
        return False
    return True


async def helpers(session: AsyncSession, interview: Interview) -> list[User]:
    """Who to tell by email: the interview's recruiter and whoever scheduled it, as far as they
    may answer; without one, some of the organisation's administrators."""
    wanted = [i for i in dict.fromkeys((interview.recruiter_id, interview.created_by)) if i]
    people = (await session.scalars(select(User).where(User.id.in_(wanted)))).all()
    able = [user for user in people if await _may_help(session, user, interview)]
    if able:
        return able
    admins: Sequence[User] = (
        await session.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "org_admin", User.status == "active")
            .order_by(User.created_at)
            .limit(ADMINS_TOLD)
        )
    ).all()
    return [user for user in admins if await _may_help(session, user, interview)]


async def _tell(
    session: AsyncSession, interview: Interview, request: HelpRequest, settings: IdentitySettings
) -> None:
    """One email to each helper who wants one (ADR-0152) and to the organisation's support
    address: who asks, about what, and where to answer. What the candidate wrote stays in the
    app."""
    organization = await session.get_one(Organization, interview.organization_id)
    candidate = await session.get_one(Candidate, interview.candidate_id)
    job = await session.get_one(Job, interview.job_id)
    people = await helpers(session, interview)
    emailed = await help_requested(session, interview, [user.id for user in people], request.id)
    to = {
        user.email.casefold(): (user.email, user.locale) for user in people if user.id in emailed
    }
    if organization.support_email:
        address = organization.support_email
        to.setdefault(address.casefold(), (address, organization.default_locale))
    if not to and not people:
        log.warning("Interview %s: nobody can be told that help is needed", interview.id)
    origin = settings.web_origin.rstrip("/")
    for email, locale in to.values():
        await queue_mail(
            session,
            organization_id=organization.id,
            template="help_requested",
            to=email,
            locale=locale,
            context={
                "name": candidate.name,
                "job": job.title,
                "interview": reference(interview.number),
                "reason": request.reason,
                "when": asked_when(request),
                "link": f"{origin}/interviews?help={request.id}",
            },
        )
