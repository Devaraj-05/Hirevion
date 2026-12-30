"""What becomes of an application sent from a careers page.

1. **Sent.** The form and the resume are kept as `waiting`, and one email goes out with a link. The
   answer is the same whoever applies and whether or not they applied before, so the form tells
   nobody who has applied. Nothing reads the resume yet, and no recruiter sees anything.
2. **Confirmed.** Whoever reads the mailbox opens the link and presses the button (mail programs
   open links by themselves, so opening isn't enough). Now the person is found by that address, or
   made; the application is made; and the resume goes the way every upload goes: checked for
   malware, read, and ranked when a recruiter asks for it. It never matches somebody else's
   record by a phone number or a name that was only typed in: those are noted as a possible
   duplicate, for a person to look at.
3. **Applied before.** There is still one application a job. The newer resume and answers are added
   to it, the person is told, and so is the recruiter.
4. **Never confirmed.** After `CONFIRM_HOURS` it is deleted, with its file and its email's record.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Collection, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.branding import brand
from hirevion_core.candidate_access.accounts import ensure_account, issue_candidate_token
from hirevion_core.candidates import dedupe, future_jobs, profiles
from hirevion_core.careers import consent
from hirevion_core.careers.page import PublicPage
from hirevion_core.careers.questions import check_answers, stored_questions
from hirevion_core.db.session import Database
from hirevion_core.documents.files import MAX_BYTES, DocumentRejected, check, display_name
from hirevion_core.documents.intake import CONTENT_TYPES, BlobStore, queue
from hirevion_core.documents.pii import normalise_phone
from hirevion_core.identity.sessions import hash_token, new_token
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.locales import resolve_locale
from hirevion_core.mail.sender import queue_mail
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateAccount,
    CareersApplication,
    Document,
    FutureJobConsent,
    Job,
    JobPosting,
    MailDelivery,
)
from hirevion_core.storage.paths import BlobPath
from hirevion_core.webhooks.events import announce, application_data

log = logging.getLogger(__name__)
_audit = AuditService()

CONFIRM_HOURS = 48
# What a stranger may send: what the form names, and nothing that needs an old or odd reader.
RESUME_KINDS = frozenset({"pdf", "docx", "png", "jpeg"})
NAME_MAX, EMAIL_MAX = 200, 254
_EMAIL = re.compile(r"[^@\s<>\"'(),:;\\]+@[^@\s.<>\"'(),:;\\]+(?:\.[^@\s.<>\"'(),:;\\]+)+")
_REJECTIONS = {
    "empty": "The file is empty",
    "too-large": "Send a file of at most 10 MB",
    "unsupported-type": "Send your resume as a PDF, a Word file (.docx), a JPG or a PNG",
    "archive-bomb": "The file expands to an unreasonable size",
    "unreadable": "The file can't be read. If it has a password, take it off",
}
SWEEP_SECONDS, SWEEP_BATCH = 600, 100


@dataclass(frozen=True, slots=True)
class Form:
    """What was typed and ticked."""

    name: str
    email: str
    phone: str
    answers: Mapping[str, str]
    agreed: Collection[str]
    locale: str | None = None


@dataclass(frozen=True, slots=True)
class Checked:
    """A form that may be kept."""

    name: str
    email: str
    phone: str | None
    answers: list[dict[str, str | None]]
    consent: dict[str, Any]
    future_jobs: bool
    locale: str
    kind: str


def _line(value: str) -> str:
    return "".join(char for char in " ".join(value.split()) if char.isprintable())


async def check_form(
    page: PublicPage, posting: JobPosting, form: Form, data: bytes, now: datetime
) -> Checked:
    """Everything the form can be told to fix, before anything is kept."""
    name, email = _line(form.name), form.email.strip()
    if not name:
        raise Invalid("name-required", "Write your name", field="name")
    if len(name) > NAME_MAX:
        raise Invalid("too-long", f"Use at most {NAME_MAX} characters", field="name")
    if len(email) > EMAIL_MAX or not _EMAIL.fullmatch(email) or not email.isprintable():
        raise Invalid("email-invalid", "Give an email address like name@example.com", field="email")
    typed = form.phone.strip()
    phone = normalise_phone(typed) if typed else None
    if typed and phone is None:
        raise Invalid(
            "phone-invalid", "Give the number with its area or country code", field="phone"
        )
    answers = check_answers(stored_questions(posting.questions), form.answers)
    try:
        kind = await asyncio.to_thread(check, data, set(RESUME_KINDS), max_bytes=MAX_BYTES)
    except DocumentRejected as error:
        raise Invalid(
            f"resume-{error.code}", _REJECTIONS.get(error.code, "Unsupported file"), field="resume"
        ) from error
    agreed = consent.answered(
        page.brand.name, form.locale, form.agreed, now, future_days=page.future_days
    )
    return Checked(
        name=name,
        email=email,
        phone=phone,
        answers=answers,
        consent=agreed,
        future_jobs="future_jobs" in form.agreed,
        locale=resolve_locale(form.locale),
        kind=kind,
    )


async def keep(
    session: AsyncSession,
    page: PublicPage,
    job: Job,
    checked: Checked,
    data: bytes,
    filename: str,
    blobs: BlobStore,
    *,
    settings: IdentitySettings,
    now: datetime,
    write: bool,
    ip: str | None,
    user_agent: str | None,
) -> CareersApplication:
    """Keeps the application until it is confirmed, and writes to the address given. With `write`
    off (that mailbox was written to too often) no email goes out, and nothing else differs."""
    application_id, token = uuid7(), new_token()
    # Where the resume's document will find it: confirming moves nothing.
    key = f"jobs/{job.id}/resumes/{application_id}.{checked.kind}"
    path = BlobPath(page.organization_id, key)
    await blobs.put(path, data, CONTENT_TYPES[checked.kind])
    try:
        row = CareersApplication(
            id=application_id,
            organization_id=page.organization_id,
            job_id=job.id,
            name=checked.name,
            email=checked.email,
            phone=checked.phone,
            locale=checked.locale,
            answers=checked.answers,
            filename=display_name(filename),
            content_type=CONTENT_TYPES[checked.kind],
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            blob_path=key,
            token_hash=hash_token(token),
            expires_at=now + timedelta(hours=CONFIRM_HOURS),
            future_jobs=checked.future_jobs,
            consent=checked.consent,
            ip=ip,
            user_agent=(user_agent or "")[:500] or None,
        )
        session.add(row)
        await session.flush()
        if write:
            origin = settings.candidate_origin.rstrip("/")
            row.delivery_id = await queue_mail(
                session,
                organization_id=page.organization_id,
                template="careers_confirm",
                to=checked.email,
                locale=checked.locale,
                context={
                    "name": checked.name,
                    "organization": page.brand.name,
                    "job": job.title,
                    "link": f"{origin}/careers/confirm/{token}",
                    "hours": str(CONFIRM_HOURS),
                },
            )
            await session.flush()
    except BaseException:
        with suppress(Exception):
            await blobs.delete(path)
        raise
    return row


# The link in the email

LinkState = Literal["waiting", "confirmed", "repeated"]


@dataclass(frozen=True, slots=True)
class LinkInfo:
    """What the link is about, for whoever reads the mailbox."""

    organization_id: UUID
    state: LinkState
    job_title: str
    company: str
    email: str
    filename: str | None
    account_token: str | None = None
    """A link with which they choose a password, when they have no account that works yet."""


async def _find(db: Database, token: str) -> tuple[UUID, UUID]:
    async with db.unscoped() as session:
        row = (
            await session.execute(
                text("SELECT * FROM careers_application_by_token(:hash)"),
                {"hash": hash_token(token)},
            )
        ).first()
    if row is None:
        raise _no_link()
    return row.organization_id, row.careers_application_id


def _no_link() -> NotFound:
    return NotFound(
        "careers-link-not-found",
        "This link has expired",
        detail="Apply again to get a new one.",
    )


def _info(row: CareersApplication, job: Job, company: str, token: str | None = None) -> LinkInfo:
    state: LinkState = row.status  # type: ignore[assignment]
    return LinkInfo(row.organization_id, state, job.title, company, row.email, row.filename, token)


async def look(db: Database, token: str, now: datetime | None = None) -> LinkInfo:
    """What the link would confirm. Changes nothing."""
    organization_id, row_id = await _find(db, token)
    async with db.tenant(organization_id) as session:
        row = await session.get(CareersApplication, row_id)
        if row is None or _expired(row, now or datetime.now(UTC)):
            raise _no_link()
        job = await session.get_one(Job, row.job_id)
        return _info(row, job, (await brand(session, organization_id)).name)


def _expired(row: CareersApplication, now: datetime) -> bool:
    return row.status == "waiting" and row.expires_at <= now


async def confirm(
    db: Database,
    token: str,
    *,
    settings: IdentitySettings,
    now: datetime | None = None,
    ip: str | None,
    user_agent: str | None,
) -> LinkInfo:
    """Makes the application count. Pressing the button twice changes nothing the second time."""
    moment = now or datetime.now(UTC)
    organization_id, row_id = await _find(db, token)
    async with db.tenant(organization_id) as session:
        row = await session.get(CareersApplication, row_id, with_for_update=True)
        if row is None or _expired(row, moment):
            raise _no_link()
        job = await session.get_one(Job, row.job_id)
        company = (await brand(session, organization_id)).name
        if row.status != "waiting":
            return _info(row, job, company)
        candidate = await _person(session, row)
        application, repeated = await _application(session, row, candidate)
        document = Document(
            id=row.id,
            organization_id=organization_id,
            kind="resume",
            job_id=row.job_id,
            # Known before it is read: the resume's own address and name decide nothing (see
            # `profiles.build`).
            candidate_id=candidate.id,
            filename=row.filename,
            content_type=row.content_type,
            size=row.size,
            sha256=row.sha256,
            blob_path=row.blob_path,
            status="uploaded",
        )
        session.add(document)
        await session.flush()
        if application.document_id is None:
            application.document_id = document.id
        await queue(session, document)
        row.status = "repeated" if repeated else "confirmed"
        row.confirmed_at = moment
        row.candidate_id, row.application_id = candidate.id, application.id
        if row.delivery_id is not None:
            delivery = await session.get(MailDelivery, row.delivery_id)
            if delivery is not None:
                delivery.candidate_id = candidate.id
        account = await ensure_account(session, candidate, locale=row.locale)
        if account.email_verified_at is None and account.email.casefold() == row.email.casefold():
            account.email_verified_at = moment
        link = await _account_link(session, account, settings, moment)
        await _future_jobs(session, row, candidate, moment)
        await _audit.append(
            session,
            organization_id,
            AuditEntry(
                action="careers.applied",
                resource_type="application",
                resource_id=str(application.id),
                actor_type="candidate",
                actor_id=str(account.id),
                ip=ip,
                user_agent=user_agent,
                details={
                    "job_id": str(row.job_id),
                    "document_id": str(document.id),
                    "applied_before": repeated,
                    "future_jobs": row.future_jobs,
                },
            ),
        )
        await _tell(session, row, candidate, account, job, company, link, settings)
        return _info(row, job, company, link)


async def _person(session: AsyncSession, row: CareersApplication) -> Candidate:
    """The person with this confirmed address, or a new one."""
    await profiles.one_at_a_time(session, row.organization_id)
    found = await dedupe.match(session, email=row.email, phone=row.phone, name=row.name)
    if found.candidate is not None and found.reason == "email":
        if not found.candidate.phone and row.phone:
            found.candidate.phone = row.phone
        return found.candidate
    maybe = found.candidate.id if found.candidate is not None else found.possible_duplicate_of
    candidate = Candidate(
        organization_id=row.organization_id,
        name=row.name,
        email=row.email,
        phone=row.phone,
        flags={"possible_duplicate_of": str(maybe)} if maybe is not None else {},
    )
    session.add(candidate)
    await session.flush()
    await announce(
        session, row.organization_id, "candidate.created", {"candidate_id": str(candidate.id)}
    )
    return candidate


async def _application(
    session: AsyncSession, row: CareersApplication, candidate: Candidate
) -> tuple[Application, bool]:
    """The one application of this person for this job, and whether they had applied before (a
    resume that a recruiter uploaded isn't them applying)."""
    application = await session.scalar(
        select(Application).where(
            Application.job_id == row.job_id, Application.candidate_id == candidate.id
        )
    )
    if application is not None:
        earlier = await session.scalar(
            select(CareersApplication.id)
            .where(CareersApplication.application_id == application.id)
            .limit(1)
        )
        return application, earlier is not None
    application = Application(
        organization_id=row.organization_id,
        candidate_id=candidate.id,
        job_id=row.job_id,
        stage="uploaded",
        source="careers",
    )
    session.add(application)
    await session.flush()
    await announce(
        session, row.organization_id, "application.created", application_data(application)
    )
    return application, False


async def _account_link(
    session: AsyncSession, account: CandidateAccount, settings: IdentitySettings, now: datetime
) -> str | None:
    """A link to choose a password with; None for someone who has one, or may not sign in."""
    if account.status != "invited":
        return None
    return await issue_candidate_token(
        session,
        account,
        "set_password",
        ttl=timedelta(hours=settings.candidate_link_hours),
        now=now,
        keep_earlier=True,
    )


async def _future_jobs(
    session: AsyncSession, row: CareersApplication, candidate: Candidate, now: datetime
) -> None:
    """Their consent to be kept for later jobs, when they ticked that box: the record the portal
    keeps, where they can take it back (ADR-0144). As there, agreeing again is a new record with
    the words they read this time."""
    if not row.future_jobs:
        return
    await session.execute(
        update(FutureJobConsent)
        .where(
            FutureJobConsent.candidate_id == candidate.id, FutureJobConsent.withdrawn_at.is_(None)
        )
        .values(withdrawn_at=now)
    )
    wording = next(
        str(item["text"])
        for item in row.consent["items"]
        if item["purpose"] == future_jobs.CONSENT_KIND
    )
    session.add(
        FutureJobConsent(
            organization_id=row.organization_id,
            candidate_id=candidate.id,
            channel="careers",
            notice_version=str(row.consent["notice_version"]),
            wording=wording,
            locale=row.locale,
            ip=row.ip,
            given_at=row.created_at,
            keep_until=row.created_at + timedelta(days=int(row.consent["future_days"])),
        )
    )
    await session.flush()


async def _tell(
    session: AsyncSession,
    row: CareersApplication,
    candidate: Candidate,
    account: CandidateAccount,
    job: Job,
    company: str,
    link: str | None,
    settings: IdentitySettings,
) -> None:
    """The receipt, with the way to the portal. An account that was switched off gets none."""
    if account.status == "disabled":
        return
    origin = settings.candidate_origin.rstrip("/")
    await queue_mail(
        session,
        organization_id=row.organization_id,
        template="careers_received",
        to=row.email,
        locale=row.locale,
        candidate_id=candidate.id,
        context={
            "name": row.name,
            "organization": company,
            "job": job.title,
            "repeated": "yes" if row.status == "repeated" else "",
            "new": "yes" if link else "",
            "link": f"{origin}/invitation/{link}" if link else f"{origin}/applications",
        },
    )


# Applications nobody confirmed


class CareersSweeper:
    """Deletes applications whose link ran out: the row, the file and the email's record."""

    def __init__(self, db: Database, blobs: BlobStore) -> None:
        self._db = db
        self._blobs = blobs

    async def run_once(self, now: datetime | None = None) -> int:
        """How many went."""
        moment = now or datetime.now(UTC)
        async with self._db.unscoped() as session:
            due = (
                await session.execute(
                    text("SELECT * FROM scheduler_expired_careers_applications(:now, :limit)"),
                    {"now": moment, "limit": SWEEP_BATCH},
                )
            ).all()
        gone = 0
        for found in due:
            try:
                gone += await self._delete(
                    found.organization_id, found.careers_application_id, moment
                )
            except Exception:
                log.exception(
                    "Couldn't delete the unconfirmed application %s", found.careers_application_id
                )
        return gone

    async def _delete(self, organization_id: UUID, row_id: UUID, now: datetime) -> int:
        async with self._db.tenant(organization_id) as session:
            row = await session.get(CareersApplication, row_id, with_for_update=True)
            if row is None or not _expired(row, now):
                return 0
            # The file first: a failure leaves the row to try again, never a file nobody knows.
            await self._blobs.delete(BlobPath(organization_id, row.blob_path))
            if row.delivery_id is not None:
                await session.execute(
                    delete(MailDelivery).where(MailDelivery.id == row.delivery_id)
                )
            await session.delete(row)
        return 1

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                while await self.run_once() == SWEEP_BATCH:
                    pass
            except Exception:
                log.exception("Looking for unconfirmed applications failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), SWEEP_SECONDS)
