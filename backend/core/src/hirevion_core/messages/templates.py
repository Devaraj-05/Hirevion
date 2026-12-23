"""The organisation's own texts. A changed text is a new version; the earlier ones are kept, and
what was sent keeps the words it was sent with."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.messages.fields import check
from hirevion_core.models import MessageTemplate, MessageTemplateVersion
from hirevion_core.models.message import PURPOSES

NAME_MAX = 80
MAX_TEMPLATES = 100


async def templates(session: AsyncSession) -> Sequence[MessageTemplate]:
    return (
        await session.scalars(
            select(MessageTemplate)
            .where(MessageTemplate.archived_at.is_(None))
            .order_by(func.lower(MessageTemplate.name), MessageTemplate.id)
        )
    ).all()


async def template(
    session: AsyncSession, template_id: UUID, *, lock: bool = False
) -> MessageTemplate:
    row = await session.get(MessageTemplate, template_id, with_for_update=lock)
    if row is None or row.archived_at is not None:
        raise NotFound("template-not-found", "No such message template")
    return row


async def versions(session: AsyncSession, template_id: UUID) -> Sequence[MessageTemplateVersion]:
    await template(session, template_id)
    return (
        await session.scalars(
            select(MessageTemplateVersion)
            .where(MessageTemplateVersion.template_id == template_id)
            .order_by(MessageTemplateVersion.version.desc())
        )
    ).all()


def _name(value: str) -> str:
    name = " ".join(value.split())
    if not name or len(name) > NAME_MAX:
        raise Invalid("invalid-name", f"Give it a name of up to {NAME_MAX} letters", field="name")
    return name


async def _save(session: AsyncSession, row: MessageTemplate, actor: Actor) -> None:
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError as error:
        if "uq_message_templates_name" in str(error.orig):
            raise Conflict(
                "name-taken", "A message template has that name already", field="name"
            ) from error
        raise
    session.add(
        MessageTemplateVersion(
            organization_id=row.organization_id,
            template_id=row.id,
            version=row.version,
            name=row.name,
            subject=row.subject,
            body=row.body,
            created_by=actor.user_id,
        )
    )
    await session.flush()


async def create(
    session: AsyncSession, actor: Actor, *, purpose: str, name: str, subject: str, body: str
) -> MessageTemplate:
    if purpose not in PURPOSES:
        raise Invalid("unknown-purpose", "Unknown kind of message", field="purpose")
    subject, body = check(subject, body)
    count = await session.scalar(
        select(func.count())
        .select_from(MessageTemplate)
        .where(MessageTemplate.archived_at.is_(None))
    )
    if (count or 0) >= MAX_TEMPLATES:
        raise Conflict("too-many-templates", f"Keep to {MAX_TEMPLATES} message templates")
    row = MessageTemplate(
        organization_id=actor.organization_id,
        purpose=purpose,
        name=_name(name),
        subject=subject,
        body=body,
        version=1,
        updated_by=actor.user_id,
    )
    await _save(session, row, actor)
    await record(
        session,
        actor,
        "message_template.created",
        "message_template",
        row.id,
        details={"purpose": purpose, "name": row.name},
    )
    return row


async def update(
    session: AsyncSession, actor: Actor, template_id: UUID, *, name: str, subject: str, body: str
) -> MessageTemplate:
    row = await template(session, template_id, lock=True)
    subject, body = check(subject, body)
    name = _name(name)
    if (row.name, row.subject, row.body) == (name, subject, body):
        return row
    row.name, row.subject, row.body = name, subject, body
    row.version += 1
    row.updated_by = actor.user_id
    await _save(session, row, actor)
    await record(
        session,
        actor,
        "message_template.updated",
        "message_template",
        row.id,
        details={"name": row.name, "version": row.version},
    )
    return row


async def archive(session: AsyncSession, actor: Actor, template_id: UUID) -> None:
    row = await template(session, template_id, lock=True)
    row.archived_at = datetime.now(UTC)
    await session.flush()
    await record(
        session,
        actor,
        "message_template.archived",
        "message_template",
        row.id,
        details={"name": row.name},
    )
