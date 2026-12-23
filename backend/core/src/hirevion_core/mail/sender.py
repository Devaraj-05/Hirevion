"""Queueing an email in the outbox, with the row that will say what became of it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.branding import brand
from hirevion_core.mail.render import MailTemplate, RenderedMail
from hirevion_core.mail.sealing import sealed_context
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.mail.smtp import SmtpSender
from hirevion_core.models import MailDelivery
from hirevion_core.outbox import publish_event

MAIL_TOPIC = "mail"
__all__ = ["MAIL_TOPIC", "MailSender", "SmtpSender", "queue_mail"]


class MailSender(Protocol):
    async def send(self, to: str, mail: RenderedMail) -> str | None:
        """Hands the email over; the server's own id for it, when it names one."""
        ...


async def queue_mail(
    session: AsyncSession,
    *,
    organization_id: UUID,
    template: MailTemplate,
    to: str,
    locale: str,
    context: Mapping[str, str],
    settings: MailSettings | None = None,
    candidate_id: UUID | None = None,
    headers: Mapping[str, str] | None = None,
    calendar: str | None = None,
) -> UUID:
    """Writes the email to the outbox in the caller's transaction: it goes out only if that
    commits. It carries the organisation's brand as it is now (ADR-0060), the logo as a path the
    consumer makes absolute. A link or a code that lets its reader in is sealed under
    `HV_MAIL_KEY`, and only the consumer opens it (ADR-0123).

    The id given back is the email's delivery (`mail_deliveries`, ADR-0121); `candidate_id` says
    whose it is, so it is shown with them and deleted with them. `calendar` is an .ics file to go
    with it (ADR-0122)."""
    look = await brand(session, organization_id)
    values, sealed = sealed_context(settings or load_mail_settings(), to, context)
    payload: dict[str, object] = {"template": template, "to": to, "locale": locale}
    if sealed:
        payload["sealed"] = sealed
    payload.update({"context": values, "brand": look.as_payload()})
    if headers:
        payload["headers"] = dict(headers)
    if calendar:
        payload["calendar"] = calendar
    # The consumer drops an email whose row is gone: the person was deleted meanwhile.
    payload["tracked"] = True
    delivery_id = await publish_event(session, organization_id, MAIL_TOPIC, payload)
    session.add(
        MailDelivery(
            id=delivery_id,
            organization_id=organization_id,
            candidate_id=candidate_id,
            template=template,
            address=to,
        )
    )
    await session.flush()
    return delivery_id
