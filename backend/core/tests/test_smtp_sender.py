"""Sending over kept connections (ADR-0121), against a small SMTP server that counts them."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from email import message_from_bytes
from email.policy import default

import aiosmtplib
import pytest

from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.mail.smtp import IDLE_SECONDS, RecipientRefused, SmtpSender

UNSUBSCRIBE = f"<https://candidate.acme.example.test/api/v1/mail/preferences/{'Ab-_' * 16}/stop>"
MAIL = RenderedMail("Hello", "Hello Asha", "<p>Hello Asha</p>", reference="a" * 32 + "-" + "b" * 32)


@dataclass
class Server:
    """Speaks enough SMTP to take an email. `refuse` answers a recipient; `drop_after` closes the
    connection by itself after so many emails, as a server that is tired of waiting does."""

    port: int = 0
    refuse: dict[str, str] = field(default_factory=dict)
    drop_after: int | None = None
    lose_data: int = 0
    connections: int = 0
    open: int = 0
    most_open: int = 0
    taken: list[tuple[str, str, bytes]] = field(default_factory=list)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self.open += 1
        self.most_open = max(self.most_open, self.open)
        sent, sender, to = 0, "", ""

        async def say(line: str) -> None:
            writer.write(f"{line}\r\n".encode())
            await writer.drain()

        try:
            await say("220 test ESMTP")
            while line := (await reader.readline()).decode().strip():
                verb = line[:4].upper()
                if verb in ("EHLO", "HELO"):
                    await say("250 test")
                elif verb == "MAIL":
                    sender = line[10:].split(">")[0].strip("<> ")
                    await say("250 2.1.0 Ok")
                elif verb == "RCPT":
                    to = line[8:].split(">")[0].strip("<> ")
                    await say(self.refuse.get(to, "250 2.1.5 Ok"))
                elif verb == "DATA":
                    await say("354 go on")
                    body = await reader.readuntil(b"\r\n.\r\n")
                    if self.lose_data:
                        self.lose_data -= 1
                        return
                    self.taken.append((sender, to, body[:-3]))
                    sent += 1
                    await say(f"250 2.0.0 Ok: queued as TEST{len(self.taken):08d}")
                    if self.drop_after is not None and sent >= self.drop_after:
                        return
                elif verb == "QUIT":
                    await say("221 bye")
                    return
                else:
                    await say("250 Ok")
        finally:
            self.open -= 1
            writer.close()


@asynccontextmanager
async def running(server: Server) -> AsyncIterator[MailSettings]:
    listener = await asyncio.start_server(server.serve, "127.0.0.1", 0)
    server.port = listener.sockets[0].getsockname()[1]
    try:
        yield MailSettings(
            smtp_host="127.0.0.1",
            smtp_port=server.port,
            smtp_username="",
            smtp_starttls=False,
            mail_from="Acme <no-reply@acme.example.test>",
            smtp_connections=3,
            smtp_per_connection=200,
        )
    finally:
        listener.close()  # not waited for: connections are kept open on purpose


async def test_many_emails_go_over_a_few_connections() -> None:
    server = Server()
    async with running(server) as settings:
        sender = SmtpSender(settings)
        ids = await asyncio.gather(*(sender.send(f"p{n}@x.test", MAIL) for n in range(120)))
        assert len(set(ids)) == 120 and all(ids)
        assert server.connections == 3 == server.most_open
        await sender.close_idle(everything=True)
        await asyncio.sleep(0.05)
        assert server.open == 0
    assert sorted(to for _, to, _ in server.taken) == sorted(f"p{n}@x.test" for n in range(120))


async def test_a_connection_is_replaced_after_its_share_and_closed_when_idle() -> None:
    server = Server()
    now = [0.0]
    async with running(server) as settings:
        sender = SmtpSender(
            settings.model_copy(update={"smtp_per_connection": 10}), clock=lambda: now[0]
        )
        for n in range(25):
            await sender.send(f"p{n}@x.test", MAIL)
        assert server.connections == 3
        now[0] = IDLE_SECONDS + 1
        await sender.close_idle()
        await asyncio.sleep(0.05)
        assert server.open == 0
        await sender.send("last@x.test", MAIL)
        assert server.connections == 4


async def test_an_email_goes_once_when_the_server_had_closed_the_connection() -> None:
    server = Server(drop_after=1)
    async with running(server) as settings:
        sender = SmtpSender(settings)
        for n in range(4):
            await sender.send(f"p{n}@x.test", MAIL)
    assert [to for _, to, _ in server.taken] == [f"p{n}@x.test" for n in range(4)]


async def test_a_loss_after_the_text_was_sent_is_reported_and_not_repeated() -> None:
    server = Server(lose_data=1)
    async with running(server) as settings:
        sender = SmtpSender(settings)
        with pytest.raises((aiosmtplib.SMTPException, OSError)):
            await sender.send("asha@x.test", MAIL)
        assert server.taken == [] and server.connections == 1
        await sender.send("asha@x.test", MAIL)  # the mail queue's own next try
    assert len(server.taken) == 1


async def test_a_missing_person_is_told_apart_from_any_other_refusal() -> None:
    server = Server(
        refuse={
            "gone@x.test": "550 5.1.1 No such user",
            "relay@x.test": "554 5.7.1 Relay access denied",
            "busy@x.test": "450 4.2.1 Try later",
        }
    )
    async with running(server) as settings:
        sender = SmtpSender(settings)
        with pytest.raises(RecipientRefused) as gone:
            await sender.send("gone@x.test", MAIL)
        assert gone.value.detail == "550 5.1.1 No such user"
        await sender.send("asha@x.test", MAIL)
        assert server.connections == 1  # the same connection goes on
        for address in ("relay@x.test", "busy@x.test"):
            with pytest.raises(aiosmtplib.SMTPRecipientRefused):
                await sender.send(address, MAIL)
        with pytest.raises(RecipientRefused):
            await sender.send("ünïcode@x.test", MAIL)


async def test_each_email_names_itself_and_where_it_bounces_to() -> None:
    server = Server()
    reference = MAIL.reference
    async with running(server) as settings:
        for provider in ("none", "sendgrid", "ses"):
            sender = SmtpSender(
                settings.model_copy(
                    update={
                        "mail_events": provider,
                        "mail_bounce_address": "bounces@acme.example.test",
                        "ses_configuration_set": "hirevion",
                    }
                )
            )
            mail = RenderedMail(
                "Grüße",
                "Hello",
                "<p>Hello</p>",
                reference,
                {"List-Unsubscribe": UNSUBSCRIBE},
            )
            await sender.send("asha@x.test", mail)
    # A mail program reads these as they are: a long value must not be cut up or encoded.
    wire = [raw.replace(b"\r\n", b"\n").decode() for _, _, raw in server.taken]
    for raw in wire:
        assert f"\nList-Unsubscribe: {UNSUBSCRIBE}\n" in raw
    assert f'\nX-SMTPAPI: {{"unique_args": {{"hirevion": "{reference}"}}}}\n' in wire[1]
    assert f"\nX-SES-MESSAGE-TAGS: hirevion={reference}\n" in wire[2]
    plain, sendgrid, ses = (message_from_bytes(raw, policy=default) for _, _, raw in server.taken)
    assert {sender for sender, _, _ in server.taken} == {"bounces@acme.example.test"}
    for message in (plain, sendgrid, ses):
        assert message["From"] == "Acme <no-reply@acme.example.test>"
        assert message["To"] == "asha@x.test"
        assert message["Subject"] == "Grüße"
        assert message["Message-ID"] == f"<{reference}@acme.example.test>"
        assert message["X-Hirevion-Delivery"] == reference
        assert message["List-Unsubscribe"] == UNSUBSCRIBE
        assert message["Date"]
    assert plain["X-SMTPAPI"] is None and plain["X-SES-MESSAGE-TAGS"] is None
    assert f'"hirevion": "{reference}"' in sendgrid["X-SMTPAPI"]
    assert ses["X-SES-MESSAGE-TAGS"] == f"hirevion={reference}"
    assert ses["X-SES-CONFIGURATION-SET"] == "hirevion"
