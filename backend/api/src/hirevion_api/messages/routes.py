"""Emails to candidates (Q40, Q42, Q112; ADR-0121): the texts, a preview, sending to one or many,
what became of each, and who hasn't been told of a decision yet."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import idempotency_scope, own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.idempotency import Idempotency, idempotency
from hirevion_api.messages import schemas
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.access.scope import job_scope_clause, resource_scope
from hirevion_core.candidate_access.addresses import change_address
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.jobs import jobs
from hirevion_core.mail.deliveries import unblock
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages import service, templates
from hirevion_core.messages.defaults import DEFAULTS
from hirevion_core.messages.fields import FIELDS
from hirevion_core.models import (
    Application,
    Candidate,
    Interview,
    Invitation,
    Job,
    MailBlock,
    MailDelivery,
    MessageBatch,
    MessageTemplate,
    Organization,
)
from hirevion_core.reports.data import user_names

router = api_router(tags=["messages"])

Views = Annotated[Principal, requires("candidates.view")]
Manages = Annotated[Principal, requires("candidates.manage")]
Idempotent = Annotated[Idempotency, Depends(idempotency)]
Pages = Annotated[PageParams, Depends(page_params)]


def mail_settings(request: Request) -> MailSettings:
    settings: MailSettings = request.app.state.mail
    return settings


def identity(request: Request) -> IdentitySettings:
    settings: IdentitySettings = request.app.state.identity
    return settings


# The texts


@router.get("/message-templates")
async def list_message_templates(request: Request, principal: Manages) -> schemas.TemplateList:
    """The organisation's texts, and the product's own to start from."""
    async with own_tenant(request, principal) as session:
        rows = await templates.templates(session)
        organization = await session.get_one(Organization, principal.organization_id)
        texts = DEFAULTS[organization.default_locale]
        return schemas.TemplateList(
            items=[schemas.TemplateItem.model_validate(row) for row in rows],
            defaults=[
                schemas.DefaultTemplate(
                    purpose=purpose,  # type: ignore[arg-type]
                    name=text.name,
                    subject=text.subject,
                    body=text.body,
                )
                for purpose, text in texts.items()
            ],
            fields=list(FIELDS),
        )


@router.post("/message-templates", status_code=201)
async def create_message_template(
    body: schemas.EmailTemplateBody, request: Request, principal: Manages, idem: Idempotent
) -> schemas.TemplateItem:
    async with own_tenant(request, principal) as session:

        async def create() -> schemas.TemplateItem:
            row = await templates.create(
                session,
                principal.actor(request),
                purpose=body.purpose,
                name=body.name,
                subject=body.subject,
                body=body.body,
            )
            await session.refresh(row)
            return schemas.TemplateItem.model_validate(row)

        return await idem.run(
            session, principal.organization_id, idempotency_scope(principal), create
        )


@router.put("/message-templates/{template_id}")
async def update_message_template(
    template_id: UUID, body: schemas.TemplateText, request: Request, principal: Manages
) -> schemas.TemplateItem:
    """A changed text is a new version; the earlier ones are kept."""
    async with own_tenant(request, principal) as session:
        row = await templates.update(
            session,
            principal.actor(request),
            template_id,
            name=body.name,
            subject=body.subject,
            body=body.body,
        )
        await session.refresh(row)
        return schemas.TemplateItem.model_validate(row)


@router.get("/message-templates/{template_id}/versions")
async def list_message_template_versions(
    template_id: UUID, request: Request, principal: Manages
) -> list[schemas.TemplateVersion]:
    async with own_tenant(request, principal) as session:
        rows = await templates.versions(session, template_id)
        return [schemas.TemplateVersion.model_validate(row) for row in rows]


@router.delete("/message-templates/{template_id}", status_code=204)
async def archive_message_template(template_id: UUID, request: Request, principal: Manages) -> None:
    """Takes the text off the list; what was sent with it stays as it was."""
    async with own_tenant(request, principal) as session:
        await templates.archive(session, principal.actor(request), template_id)


# Sending


@router.post("/messages/preview")
async def preview_message(
    body: schemas.PreviewBody, request: Request, principal: Manages
) -> schemas.MessagePreview:
    """Who would get the message, who wouldn't and why, and the email as one of them would read
    it. Changes nothing."""
    async with own_tenant(request, principal) as session:
        people, letter = await service.preview(
            session,
            principal.actor(request),
            await resource_scope(session, principal.user_id),
            body.application_ids,
            body.draft(),
            show=body.show,
            deciding=body.deciding,
            settings=identity(request),
        )
        return schemas.MessagePreview(
            recipients=[
                schemas.PreviewRecipient(
                    application_id=person.application.id,
                    candidate_id=person.candidate.id,
                    name=person.candidate.name,
                    email=person.candidate.email,
                    job_title=person.job.title,
                    skip=person.skip,  # type: ignore[arg-type]
                    sent_before=person.sent_before,
                )
                for person in people
            ],
            to=letter.to,
            subject=letter.subject,
            text=letter.body,
        )


@router.post("/messages", status_code=201)
async def send_message(
    body: schemas.MessageBody, request: Request, principal: Manages, idem: Idempotent
) -> schemas.BatchDetail:
    """Sends one private email to each candidate chosen who can get it, now or at `send_at`."""
    async with own_tenant(request, principal) as session:

        async def create() -> schemas.BatchDetail:
            sent = await service.send(
                session,
                principal.actor(request),
                await resource_scope(session, principal.user_id),
                body.application_ids,
                body.draft(),
                settings=identity(request),
                mail=mail_settings(request),
            )
            return await _detail(session, principal, sent)

        return await idem.run(
            session, principal.organization_id, idempotency_scope(principal), create
        )


async def email_decision(
    session: AsyncSession,
    request: Request,
    principal: Principal,
    application_ids: Sequence[UUID],
    purpose: str,
    email: schemas.EmailText,
) -> schemas.EmailOutcome:
    """The email of a decision just made, in the decision's own transaction. That nobody could get
    it doesn't undo the decision: the answer says so."""
    try:
        sent = await service.send(
            session,
            principal.actor(request),
            await resource_scope(session, principal.user_id),
            application_ids,
            email.draft(purpose),
            settings=identity(request),
            mail=mail_settings(request),
        )
    except Conflict as error:
        if error.code != "nobody-to-email":
            raise
        return schemas.EmailOutcome(batch_id=None, recipients=0, skipped=len(application_ids))
    counts = (await service.counts(session, [sent.id])).get(sent.id, {})
    skipped = counts.get("skipped", 0)
    return schemas.EmailOutcome(
        batch_id=sent.id, recipients=sum(counts.values()) - skipped, skipped=skipped
    )


@router.get("/messages/{batch_id}")
async def get_message(batch_id: UUID, request: Request, principal: Views) -> schemas.BatchDetail:
    """What was sent, and what became of each email."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        return await _detail(session, principal, await service.batch(session, scope, batch_id))


@router.post("/messages/{batch_id}/cancel")
async def cancel_message(
    batch_id: UUID, request: Request, principal: Manages
) -> schemas.BatchDetail:
    """Stops the emails that are still waiting for their time."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        found = await service.cancel(session, principal.actor(request), scope, batch_id)
        return await _detail(session, principal, found)


async def _template_names(
    session: AsyncSession, batches: Sequence[MessageBatch]
) -> dict[UUID, str]:
    ids = {batch.template_id for batch in batches if batch.template_id is not None}
    rows = await session.execute(
        select(MessageTemplate.id, MessageTemplate.name).where(MessageTemplate.id.in_(ids))
    )
    return {row[0]: row[1] for row in rows}


def _summary(
    batch: MessageBatch, counts: dict[str, int], names: dict[UUID, str], people: dict[UUID, str]
) -> schemas.BatchSummary:
    return schemas.BatchSummary(
        id=batch.id,
        purpose=batch.purpose,  # type: ignore[arg-type]
        subject=batch.subject,
        template_name=names.get(batch.template_id) if batch.template_id else None,
        send_at=batch.send_at,
        created_at=batch.created_at,
        created_by_name=people.get(batch.created_by),
        counts=counts,  # type: ignore[arg-type]
    )


async def _detail(
    session: AsyncSession, principal: Principal, batch: MessageBatch
) -> schemas.BatchDetail:
    await session.refresh(batch)
    scope = await resource_scope(session, principal.user_id)
    rows = await service.items(session, scope, batch.id)
    counts: dict[str, int] = {}
    for item, _ in rows:
        counts[item.status] = counts.get(item.status, 0) + 1
    summary = _summary(
        batch,
        counts,
        await _template_names(session, [batch]),
        await user_names(session, {batch.created_by}),
    )
    return schemas.BatchDetail(
        **summary.model_dump(),
        body=batch.body,
        items=[
            schemas.MessageItem(
                id=item.message.id,
                application_id=item.message.application_id,
                candidate_id=candidate.id,
                name=candidate.name,
                email=item.delivery.address if item.delivery else candidate.email,
                status=item.status,  # type: ignore[arg-type]
                reason=item.reason,  # type: ignore[arg-type]
                detail=item.detail,
                subject=item.message.subject,
                text=item.message.body,
                send_at=item.message.send_at,
                sent_at=item.delivery.sent_at if item.delivery else None,
                settled_at=item.delivery.settled_at if item.delivery else None,
            )
            for item, candidate in rows
        ],
    )


# By job and by candidate


@router.get("/jobs/{job_id}/messages")
async def list_job_messages(
    job_id: UUID, request: Request, principal: Views, page: Pages
) -> Page[schemas.BatchSummary]:
    """What was sent to the job's candidates, the latest first."""
    async with own_tenant(request, principal) as session:
        await jobs.require_in_scope(
            session, job_id, await resource_scope(session, principal.user_id)
        )
        rows, next_cursor = await paginate(
            session,
            select(MessageBatch).where(MessageBatch.job_id == job_id),
            order_by=(MessageBatch.created_at, MessageBatch.id),
            descending=True,
            params=page,
        )
        counts = await service.counts(session, [row.id for row in rows])
        names = await _template_names(session, rows)
        people = await user_names(session, {row.created_by for row in rows})
        return Page(
            items=[_summary(row, counts.get(row.id, {}), names, people) for row in rows],
            next_cursor=next_cursor,
        )


@router.get("/jobs/{job_id}/not-told")
async def candidates_not_told(
    job_id: UUID, request: Request, principal: Views
) -> schemas.NotToldYet:
    """Those shortlisted, selected or rejected who have had no email about it since."""
    async with own_tenant(request, principal) as session:
        await jobs.require_in_scope(
            session, job_id, await resource_scope(session, principal.user_id)
        )
        told = await service.not_told(session, job_id)
        return schemas.NotToldYet(
            **{
                decision: schemas.NotTold(count=len(ids), application_ids=ids[: service.MAX_BULK])
                for decision, ids in told.waiting.items()
            }
        )


async def _application(
    session: AsyncSession, principal: Principal, application_id: UUID
) -> tuple[Application, Candidate]:
    row = (
        await session.execute(
            select(Application, Candidate)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(Job, Job.id == Application.job_id)
            .where(
                Application.id == application_id,
                job_scope_clause(await resource_scope(session, principal.user_id)),
            )
        )
    ).first()
    if row is None:
        raise NotFound("application-not-found", "No such application")
    return row[0], row[1]


async def _emails(
    session: AsyncSession, application: Application, candidate: Candidate
) -> schemas.CandidateEmails:
    blocks = (
        (
            await session.scalars(
                select(MailBlock)
                .where(MailBlock.address == candidate.email)
                .order_by(MailBlock.created_at.desc())
            )
        ).all()
        if candidate.email
        else []
    )
    written = await service.for_application(session, application.id)
    invited = (
        await session.execute(
            select(Invitation, MailDelivery)
            .join(Interview, Interview.id == Invitation.interview_id)
            .outerjoin(MailDelivery, MailDelivery.id == Invitation.delivery_id)
            .where(Interview.application_id == application.id)
            .order_by(Invitation.created_at.desc())
            .limit(100)
        )
    ).all()
    people = await user_names(
        session,
        {
            *(batch.created_by for _, batch in written),
            *(row.created_by for row, _ in invited if row.created_by),
        },
    )
    items = [
        schemas.CandidateEmail(
            id=item.message.id,
            batch_id=batch.id,
            kind="message",
            purpose=batch.purpose,  # type: ignore[arg-type]
            subject=item.message.subject or batch.subject,
            text=item.message.body or None,
            status=item.status,  # type: ignore[arg-type]
            reason=item.reason,  # type: ignore[arg-type]
            detail=item.detail,
            created_at=item.message.created_at,
            send_at=item.message.send_at,
            created_by_name=people.get(batch.created_by),
        )
        for item, batch in written
    ] + [
        schemas.CandidateEmail(
            id=row.id,
            batch_id=None,
            kind=row.kind,  # type: ignore[arg-type]
            purpose=None,
            subject=None,
            text=None,
            status=delivery.status if delivery else None,  # type: ignore[arg-type]
            reason="undeliverable" if delivery and delivery.status == "skipped" else None,
            detail=delivery.detail if delivery else None,
            created_at=row.created_at,
            send_at=None,
            created_by_name=people.get(row.created_by) if row.created_by else None,
        )
        for row, delivery in invited
    ]
    return schemas.CandidateEmails(
        address=candidate.email,
        blocks=[
            schemas.AddressBlock(
                reason=row.reason,  # type: ignore[arg-type]
                detail=row.detail,
                created_at=row.created_at,
            )
            for row in blocks
        ],
        items=sorted(items, key=lambda item: item.created_at, reverse=True),
    )


@router.get("/applications/{application_id}/emails")
async def list_application_emails(
    application_id: UUID, request: Request, principal: Views
) -> schemas.CandidateEmails:
    """Every email to the candidate about this job, with what became of it, and whether their
    address still takes email."""
    async with own_tenant(request, principal) as session:
        application, candidate = await _application(session, principal, application_id)
        return await _emails(session, application, candidate)


@router.put("/applications/{application_id}/emails/address")
async def change_candidate_address(
    application_id: UUID, body: schemas.AddressBody, request: Request, principal: Manages
) -> schemas.CandidateEmails:
    """Puts the candidate's address right. Their sign-in moves with it and starts over there."""
    async with own_tenant(request, principal) as session:
        application, candidate = await _application(session, principal, application_id)
        await change_address(session, principal.actor(request), candidate, body.email)
        return await _emails(session, application, candidate)


@router.post("/applications/{application_id}/emails/retry-address")
async def retry_address(
    application_id: UUID, request: Request, principal: Manages
) -> schemas.CandidateEmails:
    """The address bounced, and works again: email may be sent to it once more. Someone who asked
    for no more messages can only change that themselves."""
    async with own_tenant(request, principal) as session:
        application, candidate = await _application(session, principal, application_id)
        if not candidate.email or not await unblock(session, candidate.email, ("bounced",)):
            raise Conflict("not-blocked", "This address isn't marked as failing")
        await record(
            session,
            principal.actor(request),
            "candidate.address_retried",
            "candidate",
            candidate.id,
            details={"application_id": str(application.id)},
        )
        return await _emails(session, application, candidate)
