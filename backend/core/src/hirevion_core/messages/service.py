"""Sending a message to candidates (Q42, Q112; ADR-0121).

- **A person sends it.** Nothing here is called because of a score or a status: a decision only
  offers its email.
- **One private email each.** Nobody sees who else got it.
- **What the preview shows is what goes out:** the text is filled in and stored when it is sent, not
  when the mail queue comes to it.
- **Nobody gets the same twice.** The email of a decision goes once for each decision; any other
  text once for each application, unless the sender says "again".
- **A message can wait** for a time, and be cancelled until then. When its time comes, it goes only
  if the decision it is about still stands.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope, job_scope_clause
from hirevion_core.branding import brand
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.mail.sender import queue_mail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages import stopping
from hirevion_core.messages.fields import check, fill, first_name
from hirevion_core.messages.templates import template
from hirevion_core.models import (
    Application,
    ApplicationStatusHistory,
    Candidate,
    CandidateMessage,
    Job,
    MailBlock,
    MailDelivery,
    MessageBatch,
    Organization,
    User,
)
from hirevion_core.models.message import PURPOSES
from hirevion_core.texts.service import text_candidate

MAX_BULK = 200
MAX_DELAY = timedelta(days=30)
DECISIONS = ("shortlisted", "selected", "rejected")
# A candidate already invited or further on was told so: "shortlisted" is news to nobody then.
SKIP_CODES = (
    "no_address",
    "undeliverable",
    "stopped",
    "already_sent",
    "not_decided",
)
CANCEL_CODES = ("cancelled", "decision_changed", *SKIP_CODES)


@dataclass(frozen=True, slots=True)
class Draft:
    """What a person wrote, or left as the template has it."""

    purpose: str
    subject: str
    body: str
    template_id: UUID | None = None
    send_at: datetime | None = None
    again: bool = False
    """Also to those who had this message before."""


@dataclass(frozen=True, slots=True)
class Recipient:
    application: Application
    candidate: Candidate
    job: Job
    skip: str | None = None
    """Why they get nothing, as one of `SKIP_CODES`."""
    sent_before: datetime | None = None


@dataclass(frozen=True, slots=True)
class Letter:
    to: str | None
    subject: str
    body: str


@dataclass(frozen=True, slots=True)
class Item:
    """A message with what became of it."""

    message: CandidateMessage
    delivery: MailDelivery | None

    @property
    def status(self) -> str:
        if self.message.status == "queued" and self.delivery is not None:
            return self.delivery.status
        return self.message.status

    @property
    def reason(self) -> str | None:
        if self.message.status == "queued":
            skipped = self.delivery is not None and self.delivery.status == "skipped"
            return "undeliverable" if skipped else None
        return self.message.reason

    @property
    def detail(self) -> str | None:
        return self.delivery.detail if self.delivery is not None else None


@dataclass(slots=True)
class Told:
    """How a job's decisions stand: who hasn't been told yet, by decision."""

    waiting: dict[str, list[UUID]] = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(UTC)


async def _people(
    session: AsyncSession,
    scope: ResourceScope,
    application_ids: Sequence[UUID],
    *,
    lock: bool = False,
) -> list[tuple[Application, Candidate, Job]]:
    ids = list(dict.fromkeys(application_ids))
    if not ids or len(ids) > MAX_BULK:
        raise Invalid(
            "invalid-selection", f"Choose 1 to {MAX_BULK} candidates", field="application_ids"
        )
    statement = (
        select(Application, Candidate, Job)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .join(Job, Job.id == Application.job_id)
        .where(Application.id.in_(ids), job_scope_clause(scope))
        .order_by(Application.id)
    )
    if lock:
        # Two people writing to the same candidate take turns, so the second sees the first's.
        statement = statement.with_for_update(of=Application)
    rows = [(row[0], row[1], row[2]) for row in await session.execute(statement)]
    if len(rows) != len(ids):
        raise NotFound("application-not-found", "No such application")
    place = {application_id: n for n, application_id in enumerate(ids)}
    return sorted(rows, key=lambda row: place[row[0].id])


async def _blocks(session: AsyncSession, addresses: Sequence[str]) -> dict[str, str]:
    """The blocked ones among `addresses` and why: `undeliverable` before `stopped`."""
    found: dict[str, str] = {}
    if not addresses:
        return found
    rows = await session.execute(
        select(MailBlock.address, MailBlock.reason).where(MailBlock.address.in_(addresses))
    )
    for address, reason in rows:
        code = "undeliverable" if reason == "bounced" else "stopped"
        if found.get(address.casefold()) != "undeliverable":
            found[address.casefold()] = code
    return found


def _reached() -> ColumnElement[bool]:
    """A message that went out, will, or is on its way: one that failed can be sent again."""
    return and_(
        CandidateMessage.status.in_(("scheduled", "queued")),
        or_(MailDelivery.id.is_(None), MailDelivery.status.in_(("waiting", "sent", "delivered"))),
    )


async def _sent_before(
    session: AsyncSession, draft: Draft, applications: Sequence[Application]
) -> dict[UUID, datetime]:
    """When each of them last had this message: for a decision, since it was made."""
    ids = [application.id for application in applications]
    decided = (
        select(
            ApplicationStatusHistory.application_id,
            func.max(ApplicationStatusHistory.created_at).label("at"),
        )
        .where(
            ApplicationStatusHistory.application_id.in_(ids),
            ApplicationStatusHistory.to_status == draft.purpose,
        )
        .group_by(ApplicationStatusHistory.application_id)
        .subquery()
    )
    if draft.purpose in DECISIONS:
        same = and_(
            MessageBatch.purpose == draft.purpose,
            or_(decided.c.at.is_(None), CandidateMessage.created_at >= decided.c.at),
        )
    elif draft.template_id is not None:
        same = or_(
            MessageBatch.template_id == draft.template_id,
            and_(MessageBatch.subject == draft.subject, MessageBatch.body == draft.body),
        )
    else:
        same = and_(
            MessageBatch.purpose == "general",
            MessageBatch.subject == draft.subject,
            MessageBatch.body == draft.body,
        )
    rows = await session.execute(
        select(CandidateMessage.application_id, func.max(CandidateMessage.created_at))
        .join(MessageBatch, MessageBatch.id == CandidateMessage.batch_id)
        .outerjoin(MailDelivery, MailDelivery.id == CandidateMessage.delivery_id)
        .outerjoin(decided, decided.c.application_id == CandidateMessage.application_id)
        .where(CandidateMessage.application_id.in_(ids), _reached(), same)
        .group_by(CandidateMessage.application_id)
    )
    return {row[0]: row[1] for row in rows}


def _checked(draft: Draft, now: datetime) -> Draft:
    if draft.purpose not in PURPOSES:
        raise Invalid("unknown-purpose", "Unknown kind of message", field="purpose")
    subject, body = check(draft.subject, draft.body)
    send_at = draft.send_at
    if send_at is not None:
        if send_at.tzinfo is None:
            raise Invalid("invalid-time", "Give the time with a time zone", field="send_at")
        if send_at > now + MAX_DELAY:
            raise Invalid("too-far-ahead", "Choose a time within 30 days", field="send_at")
        if send_at <= now:
            send_at = None  # the moment passed while the text was read: it goes now
    return Draft(draft.purpose, subject, body, draft.template_id, send_at, draft.again)


async def audience(
    session: AsyncSession,
    scope: ResourceScope,
    application_ids: Sequence[UUID],
    draft: Draft,
    *,
    lock: bool = False,
    deciding: bool = False,
) -> list[Recipient]:
    """Each person chosen, in the order given, with why they'd get nothing, if they would.
    `deciding` is for a decision about to be made, which nobody can have been told of."""
    rows = await _people(session, scope, application_ids, lock=lock)
    blocked = await _blocks(session, [row[1].email for row in rows if row[1].email])
    before = await _sent_before(session, draft, [row[0] for row in rows])
    people = []
    for application, candidate, job in rows:
        sent = before.get(application.id)
        undecided = draft.purpose in DECISIONS and application.hiring_status != draft.purpose
        if undecided and not deciding:
            skip: str | None = "not_decided"
        elif not candidate.email:
            skip = "no_address"
        elif candidate.email.casefold() in blocked:
            skip = blocked[candidate.email.casefold()]
        elif sent is not None and not draft.again and not deciding:
            skip = "already_sent"
        else:
            skip = None
        people.append(Recipient(application, candidate, job, skip, sent))
    return people


class _Writer:
    """Fills the text in for one person after another."""

    def __init__(
        self, organization: Organization, company: str, sender: str, settings: IdentitySettings
    ) -> None:
        self._company = company
        self._sender = sender
        self.support_email = organization.support_email or settings.support_email
        self._portal = settings.candidate_origin.rstrip("/")

    @property
    def company(self) -> str:
        return self._company

    def letter(self, draft: Draft, recipient: Recipient) -> Letter:
        name = recipient.candidate.name
        values = {
            "name": name,
            "first_name": first_name(name),
            "job": recipient.job.title,
            "company": self._company,
            "sender": self._sender,
            "support_email": self.support_email,
            "portal_link": self._portal,
        }
        return Letter(
            recipient.candidate.email,
            " ".join(fill(draft.subject, values).split()),
            fill(draft.body, values),
        )


async def _writer(
    session: AsyncSession, organization_id: UUID, user_id: UUID, settings: IdentitySettings
) -> _Writer:
    organization = await session.get_one(Organization, organization_id)
    sender = await session.get_one(User, user_id)
    return _Writer(
        organization, (await brand(session, organization_id)).name, sender.name, settings
    )


async def preview(
    session: AsyncSession,
    actor: Actor,
    scope: ResourceScope,
    application_ids: Sequence[UUID],
    draft: Draft,
    *,
    show: UUID | None = None,
    deciding: bool = False,
    settings: IdentitySettings,
) -> tuple[list[Recipient], Letter]:
    """Who would get it and who wouldn't, and the email as one of them would read it."""
    draft = _checked(draft, _now())
    people = await audience(session, scope, application_ids, draft, deciding=deciding)
    shown = next((p for p in people if p.application.id == show), None) or next(
        (p for p in people if p.skip is None), people[0]
    )
    writer = await _writer(session, actor.organization_id, actor.user_id, settings)
    return people, writer.letter(draft, shown)


async def _queue(
    session: AsyncSession,
    message: CandidateMessage,
    candidate: Candidate,
    organization: Organization,
    company: str,
    support_email: str,
    mail: MailSettings,
    job_title: str,
) -> None:
    link = stopping.token(mail, message.organization_id, message.candidate_id)
    portal = mail.candidate_origin.rstrip("/")
    message.delivery_id = await queue_mail(
        session,
        organization_id=message.organization_id,
        candidate_id=message.candidate_id,
        template="candidate_message",
        to=str(candidate.email),
        locale=organization.default_locale,
        context={
            "subject": message.subject,
            "body": message.body,
            "organization": company,
            "support_email": support_email,
            "stop_link": f"{portal}/emails/{link}",
        },
        # Mail programs show their own "unsubscribe" button for these (RFC 8058).
        headers={
            "List-Unsubscribe": f"<{portal}/api/v1/mail/preferences/{link}/stop>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    message.status = "queued"
    # Those who agreed to texts are told that there is an email, never what it says (ADR-0153).
    await text_candidate(
        session,
        message.organization_id,
        message.candidate_id,
        "message",
        {"job": job_title},
        locale=organization.default_locale,
        application_id=message.application_id,
    )


async def _within_limit(session: AsyncSession, count: int, mail: MailSettings) -> None:
    since = _now() - timedelta(days=1)
    lately = await session.scalar(
        select(func.count())
        .select_from(CandidateMessage)
        .where(
            CandidateMessage.created_at > since,
            CandidateMessage.status.in_(("scheduled", "queued")),
        )
    )
    left = mail.candidate_mail_per_day - (lately or 0)
    if count > left:
        raise Conflict(
            "daily-limit",
            f"Your organisation can send {max(left, 0)} more emails to candidates in 24 hours",
        )


async def send(
    session: AsyncSession,
    actor: Actor,
    scope: ResourceScope,
    application_ids: Sequence[UUID],
    draft: Draft,
    *,
    settings: IdentitySettings,
    mail: MailSettings,
    now: datetime | None = None,
) -> MessageBatch:
    """Sends the message, now or at its time, to everyone chosen who can get it; the others are
    kept in the batch with the reason."""
    moment = now or _now()
    draft = _checked(draft, moment)
    version = None
    if draft.template_id is not None:
        version = (await template(session, draft.template_id)).version
    people = await audience(session, scope, application_ids, draft, lock=True)
    going = [person for person in people if person.skip is None]
    if not going:
        raise Conflict("nobody-to-email", "None of the candidates chosen can get this email")
    await _within_limit(session, len(going), mail)
    jobs = {person.job.id for person in people}
    batch = MessageBatch(
        organization_id=actor.organization_id,
        job_id=next(iter(jobs)) if len(jobs) == 1 else None,
        purpose=draft.purpose,
        template_id=draft.template_id,
        template_version=version,
        subject=draft.subject,
        body=draft.body,
        send_at=draft.send_at,
        created_by=actor.user_id,
    )
    session.add(batch)
    await session.flush()
    organization = await session.get_one(Organization, actor.organization_id)
    writer = await _writer(session, actor.organization_id, actor.user_id, settings)
    for person in people:
        message = CandidateMessage(
            organization_id=actor.organization_id,
            batch_id=batch.id,
            candidate_id=person.candidate.id,
            application_id=person.application.id,
            status="skipped",
            reason=person.skip,
        )
        if person.skip is None:
            letter = writer.letter(draft, person)
            message.subject, message.body = letter.subject, letter.body
            if draft.send_at is not None:
                message.status, message.send_at = "scheduled", draft.send_at
            else:
                await _queue(
                    session,
                    message,
                    person.candidate,
                    organization,
                    writer.company,
                    writer.support_email,
                    mail,
                    person.job.title,
                )
        session.add(message)
    await session.flush()
    await record(
        session,
        actor,
        "candidate.messages_sent",
        "message_batch",
        batch.id,
        details={
            "purpose": draft.purpose,
            "template_id": str(draft.template_id) if draft.template_id else None,
            "template_version": version,
            "job_id": str(batch.job_id) if batch.job_id else None,
            "recipients": len(going),
            "skipped": len(people) - len(going),
            "send_at": draft.send_at.isoformat() if draft.send_at else None,
        },
    )
    return batch


async def send_due(
    session: AsyncSession,
    message_id: UUID,
    *,
    settings: IdentitySettings,
    mail: MailSettings,
    now: datetime,
) -> bool:
    """Sends a message whose time has come, if it is still right to; whether it went."""
    message = await session.scalar(
        select(CandidateMessage)
        .where(
            CandidateMessage.id == message_id,
            CandidateMessage.status == "scheduled",
            CandidateMessage.send_at <= now,
        )
        .with_for_update(skip_locked=True)
    )
    if message is None:
        return False
    batch = await session.get_one(MessageBatch, message.batch_id)
    application = await session.get_one(Application, message.application_id)
    candidate = await session.get_one(Candidate, message.candidate_id)
    blocked = await _blocks(session, [candidate.email] if candidate.email else [])
    reason: str | None = None
    if batch.purpose in DECISIONS and (
        application.hiring_status != batch.purpose
        or await session.scalar(  # changed and changed back: that is a new decision
            select(ApplicationStatusHistory.id)
            .where(
                ApplicationStatusHistory.application_id == application.id,
                ApplicationStatusHistory.created_at > message.created_at,
            )
            .limit(1)
        )
    ):
        reason = "decision_changed"
    elif not candidate.email:
        reason = "no_address"
    elif blocked:
        reason = next(iter(blocked.values()))
    if reason is not None:
        message.status, message.reason = "cancelled", reason
        return False
    organization = await session.get_one(Organization, message.organization_id)
    company = (await brand(session, organization.id)).name
    support = organization.support_email or settings.support_email
    job = await session.get_one(Job, application.job_id)
    await _queue(session, message, candidate, organization, company, support, mail, job.title)
    await session.flush()
    return True


async def cancel(
    session: AsyncSession, actor: Actor, scope: ResourceScope, batch_id: UUID
) -> MessageBatch:
    """Stops what of the batch hasn't gone yet."""
    found = await batch(session, scope, batch_id)
    waiting = (
        await session.scalars(
            select(CandidateMessage)
            .where(CandidateMessage.batch_id == batch_id, CandidateMessage.status == "scheduled")
            .with_for_update()
        )
    ).all()
    if not waiting:
        raise Conflict("already-sent", "These emails have gone out, or were cancelled already")
    for message in waiting:
        message.status, message.reason = "cancelled", "cancelled"
        message.cancelled_by = actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "candidate.messages_cancelled",
        "message_batch",
        batch_id,
        details={"recipients": len(waiting), "purpose": found.purpose},
    )
    return found


# Reading


async def batch(session: AsyncSession, scope: ResourceScope, batch_id: UUID) -> MessageBatch:
    """The batch, for someone who reaches the application of anyone in it."""
    found = await session.scalar(
        select(MessageBatch).where(
            MessageBatch.id == batch_id,
            MessageBatch.id.in_(
                select(CandidateMessage.batch_id)
                .join(Application, Application.id == CandidateMessage.application_id)
                .join(Job, Job.id == Application.job_id)
                .where(CandidateMessage.batch_id == batch_id, job_scope_clause(scope))
            ),
        )
    )
    if found is None:
        raise NotFound("message-not-found", "No such message")
    return found


async def items(
    session: AsyncSession, scope: ResourceScope, batch_id: UUID
) -> list[tuple[Item, Candidate]]:
    """Everyone in the batch whom the reader reaches, and what became of their email."""
    rows = await session.execute(
        select(CandidateMessage, MailDelivery, Candidate)
        .join(Application, Application.id == CandidateMessage.application_id)
        .join(Job, Job.id == Application.job_id)
        .join(Candidate, Candidate.id == CandidateMessage.candidate_id)
        .outerjoin(MailDelivery, MailDelivery.id == CandidateMessage.delivery_id)
        .where(CandidateMessage.batch_id == batch_id, job_scope_clause(scope))
        .order_by(func.lower(Candidate.name), CandidateMessage.id)
    )
    return [(Item(message, delivery), candidate) for message, delivery, candidate in rows]


async def counts(session: AsyncSession, batch_ids: Sequence[UUID]) -> dict[UUID, dict[str, int]]:
    """How many emails of each batch are in each state."""
    if not batch_ids:
        return {}
    state = func.coalesce(MailDelivery.status, CandidateMessage.status)
    rows = await session.execute(
        select(CandidateMessage.batch_id, state, func.count())
        .outerjoin(MailDelivery, MailDelivery.id == CandidateMessage.delivery_id)
        .where(CandidateMessage.batch_id.in_(batch_ids))
        .group_by(CandidateMessage.batch_id, state)
    )
    found: dict[UUID, dict[str, int]] = {}
    for batch_id, status, count in rows:
        found.setdefault(batch_id, {})[status] = count
    return found


async def for_application(
    session: AsyncSession, application_id: UUID
) -> list[tuple[Item, MessageBatch]]:
    """What was written to one candidate about one job, the latest first."""
    rows = await session.execute(
        select(CandidateMessage, MailDelivery, MessageBatch)
        .join(MessageBatch, MessageBatch.id == CandidateMessage.batch_id)
        .outerjoin(MailDelivery, MailDelivery.id == CandidateMessage.delivery_id)
        .where(CandidateMessage.application_id == application_id)
        .order_by(CandidateMessage.created_at.desc(), CandidateMessage.id.desc())
        .limit(100)
    )
    return [(Item(message, delivery), sent) for message, delivery, sent in rows]


async def not_told(session: AsyncSession, job_id: UUID) -> Told:
    """Those shortlisted, selected or rejected for the job who have had no email about it since:
    what a later "tell them" sends to. A failed or bounced email counts as not told."""
    told = (
        select(CandidateMessage.id)
        .join(MessageBatch, MessageBatch.id == CandidateMessage.batch_id)
        .outerjoin(MailDelivery, MailDelivery.id == CandidateMessage.delivery_id)
        .where(
            CandidateMessage.application_id == Application.id,
            MessageBatch.purpose == Application.hiring_status,
            _reached(),
            CandidateMessage.created_at
            >= func.coalesce(
                select(func.max(ApplicationStatusHistory.created_at))
                .where(
                    ApplicationStatusHistory.application_id == Application.id,
                    ApplicationStatusHistory.to_status == Application.hiring_status,
                )
                .correlate(Application)
                .scalar_subquery(),
                CandidateMessage.created_at,
            ),
        )
        .correlate(Application)
        .exists()
    )
    rows = await session.execute(
        select(Application.hiring_status, Application.id)
        .where(Application.job_id == job_id, Application.hiring_status.in_(DECISIONS), ~told)
        .order_by(Application.rank.asc().nulls_last(), Application.id)
    )
    found = Told({decision: [] for decision in DECISIONS})
    for status, application_id in rows:
        found.waiting[status].append(application_id)
    return found
