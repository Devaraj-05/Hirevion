"""Texts on a real database (Q113; ADR-0153): only who agreed gets one, STOP holds at once,
nothing goes at night, twice or past the limit, and what the provider reports is written down."""

from __future__ import annotations

import base64
import os
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.candidate_access.accounts import ensure_account
from hirevion_core.db.session import Database
from hirevion_core.governance.dsr import export_bundle
from hirevion_core.governance.retention import sweep
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.interview_session import live_help
from hirevion_core.interviews import assignment
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages import service as messages
from hirevion_core.models import (
    AuditLog,
    Candidate,
    CandidateAccount,
    HelpRequest,
    Interview,
    TextConsent,
    TextMessage,
)
from hirevion_core.texts import consent, reports, service
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.providers import Heard, Report
from hirevion_core.texts.wording import CHANNELS, PURPOSES, Channel, Purpose
from hirevion_core.texts.worker import TextWorker

from ..fake_texts import ACCOUNT, KEYS, PHONE_ID, FakeTexts

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOON = datetime.now(UTC).replace(hour=6, minute=30, second=0, microsecond=0)  # 12:00 in India
NIGHT = NOON + timedelta(hours=11)  # 23:00 in India
IDENTITY = IdentitySettings(hibp_enabled=False)
MAIL = MailSettings()
CONFIG: dict[str, str | None] = {
    "twilio_account_sid": ACCOUNT,
    "twilio_sms_from": "+15005550006",
    "meta_phone_number_id": PHONE_ID,
    "dlt_entity_id": "1" * 19,
    "dlt_header": "HRVION",
    "currency": "INR",
    "sms_price": "0.25",
    "whatsapp_price": "0.80",
}
TEMPLATES = {
    "sms": {purpose: {"dlt_id": "2" * 19} for purpose in PURPOSES},
    "whatsapp": {purpose: {"id": f"hirevion_{purpose}"} for purpose in PURPOSES},
}


def sealing() -> IntegrationSettings:
    key = base64.b64encode(os.urandom(32)).decode()
    return IntegrationSettings.model_validate({"integrations_key": key})


@dataclass
class Scene:
    db: Database
    hiring: Any
    sealing: IntegrationSettings
    fake: FakeTexts
    number: str

    @property
    def org(self) -> UUID:
        return self.hiring.organization_id  # type: ignore[no-any-return]

    @property
    def actor(self) -> Actor:
        return Actor(self.hiring.recruiter_id, self.org, frozenset(permissions_for(["org_admin"])))

    async def set_up(self, **changes: Any) -> None:
        given: dict[str, Any] = {
            "enabled": True,
            "sms_provider": "twilio",
            "whatsapp_provider": "meta",
            "config": CONFIG,
            "templates": TEMPLATES,
            "secrets": KEYS,
            "per_day": 500,
            **changes,
        }
        async with self.db.tenant(self.org) as session:
            await text_settings.save(session, self.actor, self.sealing, **given)

    async def ask(self, channel: Channel = "sms", *, now: datetime = NOON) -> None:
        async with self.db.tenant(self.org) as session:
            account = await self.account(session)
            await consent.ask(session, account, channel, self.number, sealing=self.sealing, now=now)

    async def account(self, session: Any) -> CandidateAccount:
        candidate = await session.get_one(Candidate, self.hiring.candidate_id)
        return await ensure_account(session, candidate, locale="en-IN")

    async def confirm(self, channel: Channel, code: str, *, now: datetime = NOON) -> bool:
        async with self.db.tenant(self.org) as session:
            account = await self.account(session)
            _, right = await consent.confirm(
                session, account, channel, code, ip="192.0.2.1", user_agent="Edge", now=now
            )
            return right

    async def agree(self, channel: Channel = "sms") -> None:
        await self.ask(channel)
        await self.work()
        assert await self.confirm(channel, self.code())

    def code(self) -> str:
        """From the text that arrived."""
        last = self.fake.sent[-1]
        words = last["Body"] if last["provider"] == "twilio" else str(last["template"])
        found = re.search(r"\b\d{6}\b", words)
        assert found
        return found.group()

    async def work(self, now: datetime = NOON) -> None:
        worker = TextWorker(self.db, MAIL, self.sealing, transport=self.fake.transport)
        await worker.run_once(now)

    async def tell(
        self, purpose: Purpose = "invitation", *, now: datetime = NOON, **more: Any
    ) -> UUID | None:
        async with self.db.tenant(self.org) as session:
            written = await service.text_candidate(
                session,
                self.org,
                self.hiring.candidate_id,
                purpose,
                {"job": "Backend Engineer", "when": "28 Dec, 10:00 AM IST"},
                locale="en-IN",
                application_id=self.hiring.application_id,
                now=now,
                **more,
            )
            return written.id if written else None

    async def texts(self) -> list[TextMessage]:
        """All but the codes, the oldest first."""
        async with self.db.tenant(self.org) as session:
            return list(
                await session.scalars(
                    select(TextMessage)
                    .where(TextMessage.purpose != "code")
                    .order_by(TextMessage.created_at, TextMessage.id)
                )
            )

    async def report(self, provider: str, *found: Report | Heard) -> None:
        async with self.db.tenant(self.org) as session:
            await reports.apply(session, provider, list(found), NOON)


@pytest.fixture
async def scene(app_db: Database, make_organization: MakeOrganization, make_hiring: Any) -> Scene:
    hiring = await make_hiring(await make_organization("Acme"))
    number = f"+9198{secrets.randbelow(10**8):08d}"
    made = Scene(app_db, hiring, sealing(), FakeTexts(), number)
    await made.set_up()
    return made


async def test_a_number_is_proved_before_anything_goes_to_it(
    scene: Scene, admin_engine: AsyncEngine
) -> None:
    assert await scene.tell() is None  # nobody agreed to anything
    await scene.ask()
    assert await scene.tell() is None  # asked, but not proved
    await scene.work()
    [sent] = scene.fake.sent
    assert sent["To"] == scene.number and "code for texts from Acme" in sent["Body"]
    code = scene.code()
    async with admin_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT to_jsonb(m)::text, sealed FROM text_messages m WHERE number = :n"),
                {"n": scene.number},
            )
        ).one()
        # The code is in no table once it is sent; only its hash waits for the answer.
        assert code not in row[0] and row[1] is None
    wrong = "000000" if code != "000000" else "111111"
    assert not await scene.confirm("sms", wrong)
    assert await scene.confirm("sms", code)
    async with scene.db.tenant(scene.org) as session:
        [agreed] = await session.scalars(select(TextConsent))
        assert agreed.active and agreed.number == scene.number and agreed.agreed_at == NOON
        assert agreed.wording and agreed.wording.startswith("Acme may send text messages")
        assert agreed.code_hash is None and agreed.pending_number is None
        [noted] = await session.scalars(
            select(AuditLog).where(AuditLog.action == "candidate.texts_agreed")
        )
        assert scene.number not in str(noted.details)
    assert await scene.tell()
    await scene.work()
    assert scene.fake.sent[-1]["Body"] == (
        "Acme invites you to an interview for Backend Engineer. Your email says what to do. "
        f"{MAIL.candidate_origin}/interviews Reply STOP to end."
    )
    [told] = await scene.texts()
    assert (told.status, told.provider_id, told.cost) == (
        "sent",
        scene.fake.sent[-1]["id"],
        Decimal("0.25") * told.segments,
    )


async def test_a_code_can_t_be_guessed_or_asked_for_again_and_again(scene: Scene) -> None:
    await scene.ask()
    await scene.work()
    code = scene.code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(consent.CODE_TRIES):
        assert not await scene.confirm("sms", wrong)
    with pytest.raises(Invalid, match="code-expired"):
        await scene.confirm("sms", code)
    await scene.ask()
    await scene.work()
    with pytest.raises(Invalid, match="code-expired"):
        await scene.confirm("sms", scene.code(), now=NOON + timedelta(minutes=11))
    await scene.ask()
    with pytest.raises(Conflict, match="too-many-codes"):
        await scene.ask()


async def test_whatsapp_goes_first_and_each_is_its_own_choice(scene: Scene) -> None:
    await scene.agree("whatsapp")
    await scene.tell("reminder")
    await scene.work()
    last = scene.fake.sent[-1]
    assert last["provider"] == "meta" and last["template"]["name"] == "hirevion_reminder"
    await scene.agree("sms")
    await scene.tell("reminder")
    async with scene.db.tenant(scene.org) as session:
        account = await scene.account(session)
        assert [(one.channel, one.offered) for one in await consent.states(session, account)] == [
            (channel, True) for channel in CHANNELS
        ]
        await consent.stop(session, account, "whatsapp", ip=None, user_agent=None, now=NOON)
    await scene.tell("reminder")
    first, waiting, by_sms = await scene.texts()
    assert (first.status, waiting.status, waiting.reason) == ("sent", "skipped", "stopped")
    assert (by_sms.channel, by_sms.status) == ("sms", "waiting")


async def test_stop_holds_at_once_also_for_what_waits(scene: Scene) -> None:
    await scene.agree()
    await scene.tell()
    await scene.report("twilio", Heard("sms", scene.number, "I will stop by"))
    assert [one.status for one in await scene.texts()] == ["waiting"]
    await scene.report("twilio", Heard("sms", scene.number, "Stop."))
    before = len(scene.fake.sent)
    await scene.work()
    assert len(scene.fake.sent) == before
    [one] = await scene.texts()
    assert (one.status, one.reason) == ("skipped", "stopped")
    assert await scene.tell() is None
    async with scene.db.tenant(scene.org) as session:
        [row] = await session.scalars(select(TextConsent))
        assert (row.stopped_by, row.active, row.agreed_at) == ("reply", False, NOON)
    # They can begin again, themselves.
    await scene.agree()
    assert await scene.tell()


async def test_a_number_the_provider_blocks_is_stopped(scene: Scene) -> None:
    await scene.agree()
    scene.fake.opted_out.add(scene.number)
    await scene.tell()
    await scene.work()
    [one] = await scene.texts()
    assert (one.status, one.reason, one.cost) == ("failed", "refused", None)
    assert await scene.tell() is None


async def test_nothing_goes_at_night_but_what_somebody_waits_for(scene: Scene) -> None:
    await scene.agree()
    await scene.tell(now=NIGHT)
    await scene.tell("help_answered", now=NIGHT)
    await scene.tell("reminder", now=NIGHT, useless_after=NIGHT + timedelta(hours=2))
    morning = (NOON + timedelta(days=1)).replace(hour=2, minute=30)
    invitation, answered, reminder = await scene.texts()
    assert (invitation.due_at, answered.due_at) == (morning, NIGHT)
    assert (reminder.status, reminder.reason) == ("skipped", "too_late")
    before = len(scene.fake.sent)
    await scene.work(NIGHT)
    assert len(scene.fake.sent) == before + 1
    await scene.work(morning)
    assert len(scene.fake.sent) == before + 2


async def test_the_day_s_limit_leaves_the_rest_unsent(scene: Scene) -> None:
    await scene.agree()  # its code counts too
    await scene.set_up(per_day=2)
    await scene.tell()
    await scene.tell()
    assert [(one.status, one.reason) for one in await scene.texts()] == [
        ("waiting", None),
        ("skipped", "limit"),
    ]


async def test_no_text_goes_twice(scene: Scene, admin_engine: AsyncEngine) -> None:
    await scene.agree()
    before = len(scene.fake.sent)

    def lost(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no answer")

    await scene.tell()
    scene.fake.says = lost
    await scene.work()
    await scene.work(NOON + timedelta(hours=1))
    [one] = await scene.texts()
    assert (one.status, one.reason, len(scene.fake.sent)) == ("failed", "unknown", before)
    # The server went down between sending and writing it down.
    crashed = await scene.tell()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE text_messages SET status = 'sending', due_at = :at WHERE id = :id"),
            {"at": NOON + timedelta(minutes=5), "id": crashed},
        )
    await scene.work(NOON + timedelta(minutes=4))
    assert (await scene.texts())[1].status == "sending"
    await scene.work(NOON + timedelta(minutes=6))
    after = (await scene.texts())[1]
    assert (after.status, after.reason, len(scene.fake.sent)) == ("failed", "unknown", before)


async def test_what_surely_wasn_t_taken_is_tried_again(scene: Scene) -> None:
    await scene.agree()
    await scene.tell()
    scene.fake.says = lambda _: httpx.Response(429)
    await scene.work()
    [one] = await scene.texts()
    assert (one.status, one.attempts) == ("waiting", 1) and one.due_at > NOON
    await scene.work(NOON + timedelta(minutes=1))
    [one] = await scene.texts()
    assert (one.status, one.attempts) == ("sent", 2)


async def test_reports_that_overtake_each_other(scene: Scene) -> None:
    await scene.agree()
    await scene.tell()
    await scene.work()
    sid = scene.fake.sent[-1]["id"]
    await scene.report("twilio", Report(sid, "delivered"))
    await scene.report("twilio", Report(sid, "sent"), Report("SM-unknown", "delivered"))
    assert [one.status for one in await scene.texts()] == ["delivered"]
    await scene.tell()
    await scene.work()
    await scene.report("twilio", Report(scene.fake.sent[-1]["id"], "failed", "Twilio 30003"))
    last = (await scene.texts())[1]
    assert (last.status, last.reason, last.detail) == ("failed", "refused", "Twilio 30003")
    async with scene.db.tenant(scene.org) as session:
        sent, failed, spent = await service.month(session, NOON)
    # The code, and both texts: a text that went out costs, wherever it ended.
    assert (sent, failed, [one.currency for one in spent]) == (3, 1, ["INR"])


async def test_without_india_s_registration_nothing_goes_to_india(scene: Scene) -> None:
    await scene.agree()
    await scene.set_up(config={"dlt_header": ""})
    assert await scene.tell() is None
    async with scene.db.tenant(scene.org) as session:
        account = await scene.account(session)
        with pytest.raises(Conflict, match="texts-not-offered"):
            await consent.ask(
                session, account, "sms", scene.number, sealing=scene.sealing, now=NOON
            )


async def test_keys_are_sealed_and_an_unfinished_set_up_stays_off(
    scene: Scene, admin_engine: AsyncEngine
) -> None:
    async with admin_engine.connect() as conn:
        stored = await conn.scalar(
            text("SELECT to_jsonb(s)::text FROM text_settings s WHERE organization_id = :o"),
            {"o": scene.org},
        )
    assert all(key not in str(stored) for key in KEYS.values())
    await scene.set_up(secrets={"meta_app_secret": "another"})
    async with scene.db.tenant(scene.org) as session:
        row = await text_settings.load(session, scene.org)
        assert row is not None
        assert text_settings.keys(row, scene.sealing) == {**KEYS, "meta_app_secret": "another"}
    with pytest.raises(Invalid, match="texts-incomplete") as refused:
        await scene.set_up(secrets={"twilio_auth_token": ""})
    assert refused.value.field == "twilio_auth_token"
    for config in ({"dlt_entity_id": "12"}, {"nonsense": "x"}, {"sms_price": "free"}):
        with pytest.raises(Invalid):
            await scene.set_up(config=config)


async def test_one_company_s_texts_are_nobody_else_s(
    scene: Scene, make_organization: MakeOrganization
) -> None:
    await scene.agree()
    await scene.tell()
    await scene.work()
    other = await make_organization("Globex")
    async with scene.db.tenant(other) as session:
        for table in (TextConsent, TextMessage):
            assert await session.scalar(select(func.count()).select_from(table)) == 0
        assert await text_settings.load(session, scene.org) is None
        with pytest.raises(NotFound):
            await reports.provider_of(session, scene.org, "twilio", scene.sealing)
        # STOP to one company isn't STOP to another.
        assert await consent.stop_number(session, "sms", scene.number, "reply", now=NOON) == 0
    assert await scene.tell()


async def test_the_texts_beside_the_emails_and_answers(scene: Scene) -> None:
    await scene.agree()
    now = datetime.now(UTC)
    everywhere = ResourceScope(
        scene.hiring.recruiter_id, organization_wide=True, team_ids=frozenset()
    )
    async with scene.db.tenant(scene.org) as session:
        made = await assignment.assign(
            session,
            scene.actor,
            Assignment(
                application_ids=[scene.hiring.application_id],
                template_id=scene.hiring.template_id,
                starts_at=now + timedelta(days=2),
                expires_at=now + timedelta(days=4),
            ),
            everywhere,
            settings=IDENTITY,
        )
        interview = await session.get_one(Interview, made.created[0].id)
        await assignment.reschedule(
            session,
            scene.actor,
            interview,
            now + timedelta(days=3),
            now + timedelta(days=5),
            reason=None,
            settings=IDENTITY,
        )
        help_request = HelpRequest(
            organization_id=scene.org,
            interview_id=interview.id,
            reason="sound",
            interview_status="invited",
            paused=False,
            created_at=now,
        )
        session.add(help_request)
        await session.flush()
        for words in ("Try the other headphones.", "Better now?"):
            await live_help.reply(session, scene.actor, help_request, words, now=now)
        await messages.send(
            session,
            scene.actor,
            everywhere,
            [scene.hiring.application_id],
            messages.Draft("general", "About your visit", "Dear {{first_name}}, hello."),
            settings=IDENTITY,
            mail=MAIL,
        )
    found = await scene.texts()
    texts = {one.purpose: one for one in found}
    # One for the first answer, not for each.
    assert len(found) == 4
    assert set(texts) == {"invitation", "change", "help_answered", "message"}
    assert "headphones" not in str([one.body for one in found])
    assert "About your visit" not in texts["message"].body
    assert "Backend Engineer" in texts["message"].body
    assert texts["invitation"].interview_id == interview.id


async def test_a_person_s_texts_are_in_their_copy_and_go_after_half_a_year(scene: Scene) -> None:
    await scene.agree()
    await scene.tell()
    await scene.ask("whatsapp")
    async with scene.db.tenant(scene.org) as session:
        bundle = await export_bundle(session, scene.actor, scene.hiring.candidate_id, now=NOON)
        assert len(bundle["tables"]["text_messages"]) == 3
        rows = bundle["tables"]["text_consents"]
        assert {row["channel"] for row in rows} == {"sms", "whatsapp"}
        assert all("code_hash" not in row for row in rows)
        assert all("sealed" not in row for row in bundle["tables"]["text_messages"])
    later = datetime.now(UTC) + timedelta(days=181)

    class NoFiles:
        async def delete(self, path: Any) -> None:
            raise AssertionError("no file belongs to a text")

    async with scene.db.tenant(scene.org) as session:
        await sweep(session, scene.org, now=later, blobs=NoFiles())
        assert await session.scalar(select(func.count()).select_from(TextMessage)) == 0
        assert await session.scalar(select(func.count()).select_from(TextConsent)) == 2
