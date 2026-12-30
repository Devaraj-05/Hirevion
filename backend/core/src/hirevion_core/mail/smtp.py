"""Sending over SMTP with kept connections (Q44; ADR-0121).

A connection is opened when there is something to send, used for up to `smtp_per_connection`
emails and closed once it has been idle for a while. A server may close one that waited: that
shows at the first command of the next email, before anything of it was sent, so it is sent again
over a new connection and never twice.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.policy import EmailPolicy
from email.utils import formatdate, parseaddr
from time import monotonic

import aiosmtplib

from hirevion_core.mail.deliveries import nobody_there
from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import MailSettings

TIMEOUT_SECONDS = 10
IDLE_SECONDS = 20
# Read by mail programs and providers as they are. Python would write a long value (a link) as an
# encoded word, which none of them takes for a link.
_PLAIN_HEADERS = frozenset(
    {"list-unsubscribe", "list-unsubscribe-post", "x-smtpapi", "x-ses-message-tags"}
)


class _WirePolicy(EmailPolicy):
    def fold_binary(self, name: str, value: str) -> bytes:
        if name.lower() in _PLAIN_HEADERS:
            return f"{name}: {value}{self.linesep}".encode("ascii")
        return super().fold_binary(name, value)


_WIRE = _WirePolicy(linesep="\r\n", cte_type="7bit")
# "Ok 0100018f...-000000" (Amazon SES), "2.0.0 Ok: queued as 4X1y...": the server's own id.
_METHOD = re.compile(r"^METHOD:([A-Z]+)\r?$", re.MULTILINE)
_TAKEN = re.compile(r"\bOk:?\s+(?:queued as\s+)?(\S{8,200})\s*$", re.IGNORECASE)


class RecipientRefused(Exception):
    """The mail server says that there is no such address."""

    def __init__(self, detail: str) -> None:
        super().__init__("the mail server refused the recipient")
        self.detail = detail


@dataclass(slots=True)
class _Connection:
    smtp: aiosmtplib.SMTP
    sent: int = 0
    used_at: float = field(default_factory=monotonic)


def provider_id(answer: str) -> str | None:
    found = _TAKEN.search(answer)
    return found[1] if found else None


def compose(settings: MailSettings, to: str, mail: RenderedMail) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = mail.subject
    message["Date"] = formatdate()
    if mail.reference:
        domain = parseaddr(settings.mail_from)[1].rpartition("@")[2] or "localhost"
        message["Message-ID"] = f"<{mail.reference}@{domain}>"
        message["X-Hirevion-Delivery"] = mail.reference
        # The provider sends these back with each report about the email.
        if settings.mail_events == "sendgrid":
            message["X-SMTPAPI"] = json.dumps({"unique_args": {"hirevion": mail.reference}})
        elif settings.mail_events == "ses":
            message["X-SES-MESSAGE-TAGS"] = f"hirevion={mail.reference}"
            if settings.ses_configuration_set:
                message["X-SES-CONFIGURATION-SET"] = settings.ses_configuration_set
    for name, value in mail.headers.items():
        message[name] = value
    message.set_content(mail.text)
    message.add_alternative(mail.html, subtype="html")
    if mail.calendar:
        _invite(message, mail.calendar)
    return message


def _invite(message: EmailMessage, calendar: str) -> None:
    """The invitation twice, as calendars send it themselves: as another form of the text, which
    mail programs read for the event (RFC 6047), and as a file to open for those that don't.

    Outlook shows the HTML beside it as the event's text, so nothing in the email is lost; of a
    `text/calendar` part elsewhere it would show only the event's own description, and with it
    lose the link the candidate signs in with. The file is `application/ics`, so that it isn't
    taken for a second invitation."""
    data = calendar.encode("utf-8")
    method = _METHOD.search(calendar)
    message.add_alternative(
        data,
        maintype="text",
        subtype="calendar",
        cte="base64",
        params={"charset": "utf-8", "method": method[1] if method else "PUBLISH"},
    )
    message.add_attachment(data, maintype="application", subtype="ics", filename="interview.ics")


class SmtpSender:
    def __init__(self, settings: MailSettings, *, clock: Callable[[], float] = monotonic) -> None:
        self._settings = settings
        self._clock = clock
        self._idle: list[_Connection] = []
        self._room = asyncio.Semaphore(max(1, settings.smtp_connections))

    async def send(self, to: str, mail: RenderedMail) -> str | None:
        """Hands the email over; the server's own id for it, when it names one. Raises
        `RecipientRefused` when there is no such address, anything else to try again."""
        body = compose(self._settings, to, mail).as_bytes(policy=_WIRE)
        sender = self._settings.mail_bounce_address or parseaddr(self._settings.mail_from)[1]
        async with self._room:
            connection = await self._reused(sender)
            if connection is None:
                connection = await self._open()
                await self._begin(connection, sender)
            try:
                answer = await self._deliver(connection, to, body)
            except RecipientRefused:
                await self._keep(connection)
                raise
            except BaseException:
                connection.smtp.close()
                raise
            connection.sent += 1
            await self._keep(connection)
        return provider_id(answer)

    async def close_idle(self, *, everything: bool = False) -> None:
        """Closes what hasn't been used for a while; the consumer calls it when it has nothing
        to send, so no connection is held open for nothing."""
        now = self._clock()
        old = [c for c in self._idle if everything or now - c.used_at > IDLE_SECONDS]
        self._idle = [c for c in self._idle if c not in old]
        for connection in old:
            await self._quit(connection)

    async def _reused(self, sender: str) -> _Connection | None:
        """A kept connection that has taken the new email's first command, if there is one."""
        await self.close_idle()
        while self._idle:
            connection = self._idle.pop()
            try:
                await self._begin(connection, sender)
            except (aiosmtplib.SMTPServerDisconnected, aiosmtplib.SMTPTimeoutError, OSError):
                connection.smtp.close()
                continue
            return connection
        return None

    async def _begin(self, connection: _Connection, sender: str) -> None:
        try:
            await connection.smtp.mail(sender)
        except aiosmtplib.SMTPResponseException:
            connection.smtp.close()
            raise

    async def _deliver(self, connection: _Connection, to: str, body: bytes) -> str:
        try:
            await connection.smtp.rcpt(to)
        except aiosmtplib.SMTPRecipientRefused as error:
            said = f"{error.code} {error.message}"
            if not nobody_there(said):
                raise
            await connection.smtp.rset()
            raise RecipientRefused(said) from error
        except (UnicodeError, ValueError) as error:
            await connection.smtp.rset()
            raise RecipientRefused("The mail server can't send to this address") from error
        return str((await connection.smtp.data(body)).message)

    async def _open(self) -> _Connection:
        settings = self._settings
        smtp = aiosmtplib.SMTP(
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username or None,
            password=settings.smtp_password.get_secret_value() or None,
            start_tls=settings.smtp_starttls,
            timeout=TIMEOUT_SECONDS,
        )
        await smtp.connect()
        return _Connection(smtp, used_at=self._clock())

    async def _keep(self, connection: _Connection) -> None:
        connection.used_at = self._clock()
        if (
            connection.smtp.is_connected
            and connection.sent < self._settings.smtp_per_connection
            and len(self._idle) < self._settings.smtp_connections
        ):
            self._idle.append(connection)
        else:
            await self._quit(connection)

    async def _quit(self, connection: _Connection) -> None:
        with contextlib.suppress(aiosmtplib.SMTPException, OSError):
            await connection.smtp.quit(timeout=2)
        connection.smtp.close()
