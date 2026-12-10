"""Queueing an email in the outbox, and sending one over SMTP."""

from __future__ import annotations

from collections.abc import Mapping
from email.message import EmailMessage
from typing import Protocol
from uuid import UUID

import aiosmtplib
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.branding import brand
from hirevion_core.mail.render import MailTemplate, RenderedMail
from hirevion_core.mail.sealing import seal
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.outbox import publish_event

MAIL_TOPIC = "mail"


class MailSender(Protocol):
    async def send(self, to: str, mail: RenderedMail) -> None: ...


async def queue_mail(
    session: AsyncSession,
    *,
    organization_id: UUID,
    template: MailTemplate,
    to: str,
    locale: str,
    context: Mapping[str, str],
    sealed: Mapping[str, str] | None = None,
    settings: MailSettings | None = None,
) -> UUID:
    """Writes the email to the outbox in the caller's transaction: it goes out only if that
    commits. The payload may hold a single-use link; the consumer deletes it once sent. It
    carries the organisation's brand as it is now (ADR-0060), the logo as a path the consumer
    makes absolute. `sealed` values (a candidate's password) join the context sealed under
    `HV_MAIL_KEY`, and only the consumer opens them (ADR-0091)."""
    look = await brand(session, organization_id)
    values = dict(context)
    payload: dict[str, object] = {"template": template, "to": to, "locale": locale}
    if sealed:
        keys = settings or load_mail_settings()
        values.update({name: seal(keys, to, value) for name, value in sealed.items()})
        payload["sealed"] = sorted(sealed)
    payload.update({"context": values, "brand": look.as_payload()})
    return await publish_event(session, organization_id, MAIL_TOPIC, payload)


class SmtpSender:
    def __init__(self, settings: MailSettings) -> None:
        self._settings = settings

    async def send(self, to: str, mail: RenderedMail) -> None:
        message = EmailMessage()
        message["From"] = self._settings.mail_from
        message["To"] = to
        message["Subject"] = mail.subject
        message.set_content(mail.text)
        message.add_alternative(mail.html, subtype="html")
        password = self._settings.smtp_password.get_secret_value()
        await aiosmtplib.send(
            message,
            hostname=self._settings.smtp_host,
            port=self._settings.smtp_port,
            username=self._settings.smtp_username or None,
            password=password or None,
            start_tls=self._settings.smtp_starttls,
            timeout=10,
        )
