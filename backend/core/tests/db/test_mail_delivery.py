"""Email through the outbox: committed changes send mail, rolled-back ones don't, failures retry.

Needs Mailpit (SMTP 1025, API 8025) from `uv run hv up`, or CI's service container. Each test
uses its own recipient and searches for it, so a developer's own Mailpit messages stay put.
"""

import asyncio
import os
import poplib
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import aiohttp
import pytest
from aiosmtplib import SMTPResponseException
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import delete, select

from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.mail.consumer import DEAD_LETTER_STREAM, MAIL_STREAM, MailConsumer
from hirevion_core.mail.deliveries import block, reference, undeliverable
from hirevion_core.mail.mailbox import BounceMailbox
from hirevion_core.mail.render import RenderedMail, render
from hirevion_core.mail.sender import SmtpSender, queue_mail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import MailDelivery
from hirevion_core.outbox import OutboxRelay

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
MAILPIT_API = os.environ.get("MAILPIT_API", "http://127.0.0.1:8025/api/v1")
MAILPIT_SMTP = int(os.environ.get("MAILPIT_SMTP_PORT", "1025"))
SETTINGS = MailSettings(smtp_host="127.0.0.1", smtp_port=MAILPIT_SMTP)
CONTEXT = {
    "name": "Ravi",
    "link": "https://app.hirevion.localhost/reset-password/x",
    "minutes": "30",
}
INTERVIEW_CONTEXT = {
    "name": "Asha",
    "organization": "Acme Talent",
    "job": "Backend Engineer",
    "duration": "45",
    "window": "12 Oct 2026, 10:00 AM to 13 Oct 2026, 11:59 PM IST",
    "download_link": "https://candidate.hirevion.localhost/download",
    "requirements": "Windows 10 22H2 or Windows 11",
    "recorded": "your screen, camera and microphone",
    "notices_link": "https://candidate.hirevion.localhost/notices",
    "support_email": "help@acme.example.test",
    "requests_link": "https://candidate.hirevion.localhost/requests",
    "account_link": "https://candidate.hirevion.localhost/forgot-password",
    "link_hours": "168",
    "reminder": "opens",
    "reason": "",
}


class RecordingSender:
    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.attempts = 0
        self.sent: list[tuple[str, RenderedMail]] = []

    async def send(self, to: str, mail: RenderedMail) -> None:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ConnectionError("SMTP is down")
        self.sent.append((to, mail))


def recipient() -> str:
    return f"mail-{uuid7().hex[-12:]}@example.test"


async def mailpit_messages(to: str) -> list[dict[str, Any]]:
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{MAILPIT_API}/search", params={"query": f'to:"{to}"'}) as response,
    ):
        response.raise_for_status()
        body = await response.json()
    return list(body["messages"])


async def wait_for_mail(to: str) -> list[dict[str, Any]]:
    for _ in range(50):
        messages = await mailpit_messages(to)
        if messages:
            return messages
        await asyncio.sleep(0.1)
    return []


async def queue(db: Database, organization_id: UUID, to: str) -> None:
    async with db.tenant(organization_id) as session:
        await queue_mail(
            session,
            organization_id=organization_id,
            template="reset_password",
            to=to,
            locale="en-IN",
            context=CONTEXT,
        )


@pytest.mark.usefixtures("empty_outbox")
async def test_a_committed_email_reaches_the_inbox(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    to = recipient()
    await queue(app_db, acme, to)

    assert await OutboxRelay(relay_db, valkey).run_once() == 1
    assert await MailConsumer(valkey, SmtpSender(SETTINGS)).run_once() == 1

    messages = await wait_for_mail(to)
    assert [m["Subject"] for m in messages] == [render("reset_password", "en-IN", CONTEXT).subject]
    # The link expires, but it shouldn't wait in Valkey either: sent entries are deleted.
    assert await valkey.xlen(MAIL_STREAM) == 0


@pytest.mark.usefixtures("empty_outbox")
async def test_a_rolled_back_email_is_never_sent(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    with pytest.raises(RuntimeError):
        async with app_db.tenant(acme) as session:
            await queue_mail(
                session,
                organization_id=acme,
                template="reset_password",
                to=recipient(),
                locale="en-IN",
                context=CONTEXT,
            )
            raise RuntimeError("the change failed")
    assert await OutboxRelay(relay_db, valkey).run_once() == 0


@pytest.mark.usefixtures("empty_outbox")
async def test_a_failed_send_is_retried(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    to = recipient()
    await queue(app_db, acme, to)
    await OutboxRelay(relay_db, valkey).run_once()

    sender = RecordingSender(failures=1)
    consumer = MailConsumer(valkey, sender, retry_idle_ms=0)
    assert await consumer.run_once() == 0
    assert await consumer.run_once() == 1
    assert [address for address, _ in sender.sent] == [to]


@pytest.mark.usefixtures("empty_outbox")
async def test_an_email_that_keeps_failing_goes_to_the_dead_letter_stream(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    await queue(app_db, acme, recipient())
    await OutboxRelay(relay_db, valkey).run_once()

    sender = RecordingSender(failures=100)
    consumer = MailConsumer(valkey, sender, retry_idle_ms=0, max_deliveries=5)
    for _ in range(8):
        await consumer.run_once()
    assert sender.attempts == 5
    assert await valkey.xlen(DEAD_LETTER_STREAM) == 1
    pending = await valkey.xpending(MAIL_STREAM, "mail")
    assert pending["pending"] == 0


@pytest.mark.usefixtures("empty_outbox")
async def test_a_republished_event_is_sent_once(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    await queue(app_db, acme, recipient())
    await OutboxRelay(relay_db, valkey).run_once()
    # The relay publishes at least once: a crash before its commit repeats the event.
    [(_, fields)] = await valkey.xrange(MAIL_STREAM)
    await valkey.xadd(MAIL_STREAM, fields)

    sender = RecordingSender()
    consumer = MailConsumer(valkey, sender)
    await consumer.run_once()
    await consumer.run_once()
    assert len(sender.sent) == 1


@pytest.mark.usefixtures("empty_outbox")
async def test_a_sealed_secret_is_readable_only_in_the_email_sent(
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: Any,
    make_organization: MakeOrganization,
) -> None:
    """A link that works once is sealed in the outbox and the stream (ADR-0123); the consumer
    opens it only to write the email, and a dead-lettered copy stays sealed."""
    from sqlalchemy import text

    acme = await make_organization("Acme")
    to = recipient()
    link = "https://candidate.hirevion.localhost/invitation/one-time-token"
    context = {
        **INTERVIEW_CONTEXT,
        "email": to,
        "account_action": "set_password",
        "account_link": link,
    }
    async with app_db.tenant(acme) as session:
        await queue_mail(
            session,
            organization_id=acme,
            template="interview_invitation",
            to=to,
            locale="en-IN",
            context=context,
        )
    async with admin_engine.connect() as conn:
        stored = await conn.scalar(
            text("SELECT payload::text FROM outbox_events WHERE payload->>'to' = :to"), {"to": to}
        )
    assert "one-time-token" not in stored and "sealed:v1:" in stored
    await OutboxRelay(relay_db, valkey).run_once()
    entries = await valkey.xrange(MAIL_STREAM)
    assert all("one-time-token" not in str(fields) for _, fields in entries)

    sender = RecordingSender()
    assert await MailConsumer(valkey, sender).run_once() == 1
    [(address, mail)] = sender.sent
    assert address == to
    assert f"Choose your password here: {link}" in mail.text and link in mail.html


# What became of each email (ADR-0121)


async def the_delivery(db: Database, organization_id: UUID, to: str) -> MailDelivery:
    async with db.tenant(organization_id) as session:
        return (await session.scalars(select(MailDelivery).where(MailDelivery.address == to))).one()


@pytest.mark.usefixtures("empty_outbox")
async def test_an_email_s_state_follows_it_from_the_queue_to_the_server(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme, to = await make_organization("Acme"), recipient()
    await queue(app_db, acme, to)
    row = await the_delivery(app_db, acme, to)
    assert (row.status, row.sent_at, row.candidate_id) == ("waiting", None, None)
    await OutboxRelay(relay_db, valkey).run_once()

    class Busy(RecordingSender):
        async def send(self, to: str, mail: RenderedMail) -> None:
            if not self.attempts:
                self.attempts += 1
                raise SMTPResponseException(451, "4.7.1 Greylisted, try again")
            await super().send(to, mail)

    consumer = MailConsumer(valkey, Busy(), retry_idle_ms=0, db=app_db)
    assert await consumer.run_once() == 0
    row = await the_delivery(app_db, acme, to)
    assert (row.status, row.detail) == ("waiting", "451 4.7.1 Greylisted, try again")
    assert await consumer.run_once() == 1
    row = await the_delivery(app_db, acme, to)
    assert row.status == "sent" and row.sent_at


@pytest.mark.usefixtures("empty_outbox")
async def test_mailpit_s_own_number_for_an_email_is_kept(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme, to = await make_organization("Acme"), recipient()
    await queue(app_db, acme, to)
    await OutboxRelay(relay_db, valkey).run_once()
    sender = SmtpSender(SETTINGS)
    assert await MailConsumer(valkey, sender, db=app_db).run_once() == 1
    await sender.close_idle(everything=True)
    row = await the_delivery(app_db, acme, to)
    [message] = await wait_for_mail(to)
    assert message["ID"] in str(row.provider_id)
    assert message["MessageID"] == f"{reference(acme, row.id)}@hirevion.localhost"


@pytest.mark.usefixtures("empty_outbox")
async def test_an_email_given_up_on_says_so_and_a_deleted_one_isn_t_sent(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    lost, gone, dead = recipient(), recipient(), recipient()
    for to in (lost, gone, dead):
        await queue(app_db, acme, to)
    async with app_db.tenant(acme) as session:
        await session.execute(delete(MailDelivery).where(MailDelivery.address == gone))
        await block(session, acme, dead, "bounced")
    await OutboxRelay(relay_db, valkey).run_once()
    sender = RecordingSender(failures=100)
    consumer = MailConsumer(valkey, sender, retry_idle_ms=0, max_deliveries=2, db=app_db)
    for _ in range(4):
        await consumer.run_once()
    assert sender.attempts == 2  # neither the deleted one's email nor the dead address's
    assert (await the_delivery(app_db, acme, lost)).status == "failed"
    assert (await the_delivery(app_db, acme, dead)).status == "skipped"
    assert (await valkey.xpending(MAIL_STREAM, "mail"))["pending"] == 0


@pytest.mark.usefixtures("empty_outbox")
async def test_an_email_isn_t_sent_again_because_its_state_couldn_t_be_written(
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    make_organization: MakeOrganization,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acme, to = await make_organization("Acme"), recipient()
    await queue(app_db, acme, to)
    await OutboxRelay(relay_db, valkey).run_once()
    sender = RecordingSender()
    consumer = MailConsumer(valkey, sender, retry_idle_ms=0, db=app_db)

    async def away(*_: Any, **__: Any) -> bool:
        return False

    with monkeypatch.context() as patch:
        patch.setattr(consumer, "_mark", away)
        await consumer.run_once()
    assert (await the_delivery(app_db, acme, to)).status == "waiting"
    await consumer.run_once()
    assert (await the_delivery(app_db, acme, to)).status == "sent"
    assert len(sender.sent) == 1 and await valkey.xlen(MAIL_STREAM) == 0


class Mailbox:
    """A POP3 server with a few messages in it."""

    def __init__(self, messages: list[bytes]) -> None:
        self.messages: dict[int, bytes] = dict(enumerate(messages, 1))
        self.break_at: int | None = None

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        removed: set[int] = set()

        def say(*lines: str) -> None:
            writer.write("".join(f"{line}\r\n" for line in lines).encode())

        say("+OK ready")
        while line := (await reader.readline()).decode().split():
            verb = line[0].upper()
            if verb == "LIST":
                say("+OK", *(f"{n} {len(m)}" for n, m in self.messages.items()), ".")
            elif verb == "RETR":
                if int(line[1]) == self.break_at:
                    break
                say("+OK")
                writer.write(self.messages[int(line[1])].replace(b"\r\n.", b"\r\n.."))
                say("", ".")
            elif verb == "DELE":
                removed.add(int(line[1]))
                say("+OK")
            elif verb == "QUIT":
                for number in removed:
                    del self.messages[number]
                say("+OK bye")
                break
            elif verb == "PASS" and line[1] != "pop-secret":
                say("-ERR no")
            else:
                say("+OK")
        writer.close()


def bounce(reference: str, to: str, status: str = "5.1.1") -> bytes:
    text = f"""\
From: Mail Delivery System <mailer-daemon@mx.example.test>
To: bounces@hirevion.localhost
Subject: Undelivered Mail
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="b"

--b
Content-Type: text/plain

It could not be delivered.
--b
Content-Type: message/delivery-status

Reporting-MTA: dns; mx.example.test

Final-Recipient: rfc822; {to}
Action: failed
Status: {status}
Diagnostic-Code: smtp; 550 {status} No such user here

--b
Content-Type: text/rfc822-headers

Message-ID: <{reference}@hirevion.localhost>
To: {to}

--b--
"""
    return text.replace("\n", "\r\n").encode()


@pytest.mark.usefixtures("empty_outbox")
async def test_the_bounce_mailbox_is_read_and_emptied(
    app_db: Database, make_organization: MakeOrganization
) -> None:
    acme = await make_organization("Acme")
    asha, ravi = recipient(), recipient()
    for to in (asha, ravi):
        await queue(app_db, acme, to)
    ids = {to: (await the_delivery(app_db, acme, to)).id for to in (asha, ravi)}
    box = Mailbox(
        [
            b"Subject: Buy now\r\n\r\nNothing of ours",
            bounce(reference(acme, ids[asha]), asha),
            b"\xff\xfe not an email",
            # Somebody else's word about an address the email didn't go to.
            bounce(reference(acme, ids[ravi]), "other@example.test"),
        ]
    )
    server = await asyncio.start_server(box.serve, "127.0.0.1", 0)
    settings = SETTINGS.model_copy(
        update={
            "bounce_pop3_host": "127.0.0.1",
            "bounce_pop3_port": server.sockets[0].getsockname()[1],
            "bounce_pop3_tls": False,
            "bounce_pop3_username": "bounces",
            "bounce_pop3_password": SecretStr("pop-secret"),
        }
    )
    reader = BounceMailbox(app_db, settings)
    try:
        box.break_at = 3
        with pytest.raises((OSError, poplib.error_proto)):
            await reader.run_once()
        assert len(box.messages) == 4  # a connection lost half way loses nothing
        box.break_at = None
        assert await reader.run_once() == 1
        assert box.messages == {}
        assert await reader.run_once() == 0
    finally:
        server.close()
    row = await the_delivery(app_db, acme, asha)
    assert (row.status, row.permanent) == ("bounced", True)
    assert "No such user here" in str(row.detail)
    assert (await the_delivery(app_db, acme, ravi)).status == "waiting"
    async with app_db.tenant(acme) as session:
        assert await undeliverable(session, asha) and not await undeliverable(session, ravi)
