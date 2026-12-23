"""Outgoing webhooks on a real database (Q164; ADR-0127): an event is written with the change it
tells about, reaches every address that wants it, is tried again when it fails, and an address
that never answers is turned off and its people told."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

import hirevion_core
from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import AccessError
from hirevion_core.access.scope import ResourceScope
from hirevion_core.db.session import Database
from hirevion_core.governance import retention
from hirevion_core.hiring import workflow
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.interviews import assignment, lifecycle
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.interviews.lifecycle import By, transition
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import Interview, WebhookDelivery, WebhookEndpoint
from hirevion_core.webhooks import service, signing
from hirevion_core.webhooks.delivery import DELAYS, EACH, WebhookWorker
from hirevion_core.webhooks.events import EVENTS, announce

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
SETTINGS = IntegrationSettings.model_validate(
    {
        "integrations_key": base64.b64encode(os.urandom(32)).decode(),
        "integrations_allow_private": True,
    }
)


class Receiver:
    """The customer's system: it checks each signature with the secrets it was given."""

    def __init__(self) -> None:
        self.secrets: dict[str, str] = {}
        self.got: list[tuple[str, dict[str, Any], str]] = []
        self.status = 200
        self.headers: dict[str, str] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        at = datetime.fromtimestamp(int(request.headers["webhook-timestamp"]), UTC)
        if not signing.verify(self.secrets[host], request.headers, request.content, now=at):
            return httpx.Response(401)
        self.got.append((host, json.loads(request.content), request.headers["webhook-id"]))
        return httpx.Response(self.status, headers=self.headers)

    @property
    def events(self) -> list[str]:
        return [body["type"] for _, body, _ in self.got]


@pytest.fixture
def receiver() -> Receiver:
    return Receiver()


@pytest.fixture
def worker(app_db: Database, receiver: Receiver) -> WebhookWorker:
    return WebhookWorker(
        app_db, load_mail_settings(), SETTINGS, transport=httpx.MockTransport(receiver)
    )


@pytest.fixture(autouse=True)
async def no_other_deliveries(admin_engine: AsyncEngine) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM webhook_endpoints"))


async def listening(
    app_db: Database,
    receiver: Receiver,
    who: Actor,
    host: str = "hooks.acme.test",
    events: tuple[str, ...] = EVENTS,
) -> UUID:
    async with app_db.tenant(who.organization_id) as session:
        row, secret = await service.create_endpoint(
            session,
            who,
            SETTINGS,
            name=host,
            url=f"https://{host}/in?token=abc",
            events=list(events),
        )
    receiver.secrets[host] = secret
    return row.id


async def happens(app_db: Database, org: UUID, event: str = "candidate.created") -> int:
    async with app_db.tenant(org) as session:
        return await announce(session, org, event, {"candidate_id": "c"}, now=NOW)


async def log_of(app_db: Database, org: UUID, endpoint: UUID) -> list[WebhookDelivery]:
    async with app_db.tenant(org) as session:
        return list(
            await session.scalars(
                select(WebhookDelivery)
                .where(WebhookDelivery.endpoint_id == endpoint)
                .order_by(WebhookDelivery.id)
            )
        )


async def endpoint_of(app_db: Database, org: UUID, endpoint: UUID) -> WebhookEndpoint:
    async with app_db.tenant(org) as session:
        return await session.get_one(WebhookEndpoint, endpoint)


async def an_admin(make_organization: MakeOrganization, make_user: Any) -> Actor:
    org = await make_organization("Acme")
    user = await make_user(org, roles=["org_admin"])
    return Actor(user, org, frozenset(permissions_for(["org_admin"])))


async def test_an_event_goes_to_each_address_that_wants_it_and_to_nobody_elses(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme, other = [await an_admin(make_organization, make_user) for _ in range(2)]
    first = await listening(app_db, receiver, acme)
    await listening(app_db, receiver, acme, "second.acme.test", ("candidate.created",))
    await listening(app_db, receiver, acme, "deaf.acme.test", ("report.ready",))
    await listening(app_db, receiver, other, "hooks.other.test")

    assert await happens(app_db, acme.organization_id) == 2
    assert await worker.run_once(NOW) == 2
    assert sorted(host for host, _, _ in receiver.got) == ["hooks.acme.test", "second.acme.test"]
    assert len({event_id for _, _, event_id in receiver.got}) == 1, "one event, one id"
    body = receiver.got[0][1]
    assert body == {
        "type": "candidate.created",
        "timestamp": NOW.isoformat(),
        "data": {"candidate_id": "c"},
    }
    [row] = await log_of(app_db, acme.organization_id, first)
    assert (row.status, row.attempts, row.response_status, row.problem) == (
        "delivered",
        1,
        200,
        None,
    )
    assert (await endpoint_of(app_db, acme.organization_id, first)).last_success_at == NOW
    assert await worker.run_once(NOW + timedelta(days=1)) == 0, "it isn't sent twice"


async def test_nothing_is_kept_of_a_change_that_wasnt_or_when_nobody_listens(
    app_db: Database, receiver: Receiver, make_organization: MakeOrganization, make_user: Any
) -> None:
    acme = await an_admin(make_organization, make_user)
    assert await happens(app_db, acme.organization_id) == 0
    endpoint = await listening(app_db, receiver, acme)
    with pytest.raises(RuntimeError):
        async with app_db.tenant(acme.organization_id) as session:
            await announce(session, acme.organization_id, "candidate.created", {})
            raise RuntimeError("the change itself failed")
    assert await log_of(app_db, acme.organization_id, endpoint) == []
    async with app_db.tenant(acme.organization_id) as session:
        with pytest.raises(ValueError):
            await announce(session, acme.organization_id, "candidate.renamed", {})


async def test_it_is_tried_again_later_and_later_until_it_arrives(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, acme.organization_id)
    receiver.status = 500
    moment = NOW
    for attempt, delay in enumerate(DELAYS[:3], start=1):
        assert await worker.run_once(moment) == 1
        [row] = await log_of(app_db, acme.organization_id, endpoint)
        assert (row.status, row.attempts, row.response_status) == ("waiting", attempt, 500)
        assert row.problem == "refused"
        wait = row.next_attempt_at - moment
        assert delay * 0.9 <= wait <= delay * 1.1
        assert await worker.run_once(moment + wait - timedelta(seconds=1)) == 0
        moment += wait
    assert (await endpoint_of(app_db, acme.organization_id, endpoint)).failing_since == NOW
    receiver.status = 200
    assert await worker.run_once(moment) == 1
    [row] = await log_of(app_db, acme.organization_id, endpoint)
    assert (row.status, row.attempts) == ("delivered", 4)
    assert (await endpoint_of(app_db, acme.organization_id, endpoint)).failing_since is None
    assert len({event_id for _, _, event_id in receiver.got}) == 1, "the id stays the same"


async def test_a_receiver_that_asks_for_time_gets_it(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, acme.organization_id)
    receiver.status, receiver.headers = 429, {"retry-after": "3600"}
    await worker.run_once(NOW)
    [row] = await log_of(app_db, acme.organization_id, endpoint)
    assert row.next_attempt_at == NOW + timedelta(hours=1)


async def test_an_address_that_never_answers_is_turned_off_and_its_people_told(
    app_db: Database,
    admin_engine: AsyncEngine,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
    audit_count: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    org = acme.organization_id
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, org)
    receiver.status = 404
    moment = NOW
    for _ in range(len(DELAYS) + 1):
        assert (await endpoint_of(app_db, org, endpoint)).enabled
        assert await worker.run_once(moment) == 1
        [row] = await log_of(app_db, org, endpoint)
        moment = max(moment, row.next_attempt_at)
    assert row.status == "failed" and row.attempts == len(DELAYS) + 1
    stopped = await endpoint_of(app_db, org, endpoint)
    assert (stopped.enabled, stopped.stopped_because) == (False, "failing")
    assert await audit_count(org, "webhook.stopped") == 1
    async with admin_engine.begin() as conn:
        mails = (
            await conn.execute(
                text(
                    "SELECT payload FROM outbox_events WHERE organization_id = :o "
                    "AND topic = 'mail' AND payload->>'template' = 'webhook_stopped'"
                ),
                {"o": org},
            )
        ).all()
    assert len(mails) == 1
    assert mails[0].payload["context"]["host"] == "hooks.acme.test"
    assert "token=abc" not in json.dumps(mails[0].payload), "an address may hold a password"

    # Nothing more is written down for it, until a person turns it on again.
    assert await happens(app_db, org) == 0
    async with app_db.tenant(org) as session:
        await service.update_endpoint(session, acme, SETTINGS, endpoint, enabled=True)
    again = await endpoint_of(app_db, org, endpoint)
    assert again.enabled and again.stopped_at is None and again.failing_since is None
    assert await happens(app_db, org) == 1


async def test_gone_means_stop_at_once(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, acme.organization_id)
    receiver.status = 410
    await worker.run_once(NOW)
    found = await endpoint_of(app_db, acme.organization_id, endpoint)
    assert (found.enabled, found.stopped_because) == (False, "gone")


async def test_a_slow_address_leaves_room_for_the_others(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    await listening(app_db, receiver, acme, "busy.acme.test", ("candidate.created",))
    await listening(app_db, receiver, acme, "calm.acme.test", ("report.ready",))
    for _ in range(EACH + 5):
        await happens(app_db, acme.organization_id)
    await happens(app_db, acme.organization_id, "report.ready")
    assert await worker.run_once(NOW) == EACH + 1
    assert "calm.acme.test" in {host for host, _, _ in receiver.got}
    assert await worker.run_once(NOW) == 5


async def test_a_new_secret_signs_beside_the_old_one_for_a_while(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    org = acme.organization_id
    endpoint = await listening(app_db, receiver, acme)
    old = receiver.secrets["hooks.acme.test"]
    async with app_db.tenant(org) as session:
        _, new = await service.change_secret(
            session, acme, SETTINGS, endpoint, overlap_hours=24, now=NOW
        )
    assert new != old
    for secret, moment, arrives in (
        (old, NOW + timedelta(hours=23), True),
        (new, NOW + timedelta(hours=23), True),
        (old, NOW + timedelta(hours=25), False),
        (new, NOW + timedelta(hours=25), True),
    ):
        receiver.secrets["hooks.acme.test"] = secret
        receiver.got.clear()
        await happens(app_db, org)
        await worker.run_once(moment)
        assert bool(receiver.got) is arrives, (secret == new, moment)
    # One that has leaked stops at once.
    async with app_db.tenant(org) as session:
        row, newest = await service.change_secret(
            session, acme, SETTINGS, endpoint, overlap_hours=0, now=NOW
        )
        assert service.signing_secrets(SETTINGS, row, now=NOW) == [newest]


async def test_an_event_can_be_sent_again_under_its_own_id(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    org = acme.organization_id
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, org)
    await worker.run_once(NOW)
    [row] = await log_of(app_db, org, endpoint)
    async with app_db.tenant(org) as session:
        again = await service.send_again(session, acme, endpoint, row.id, now=NOW)
    assert again.id != row.id and again.sent_again_by == acme.user_id
    await worker.run_once(NOW)
    assert len(receiver.got) == 2 and receiver.got[0] == receiver.got[1]
    assert [r.status for r in await log_of(app_db, org, endpoint)] == ["delivered", "delivered"]

    # One that still waits is only brought forward.
    receiver.status = 500
    await happens(app_db, org)
    await worker.run_once(NOW)
    waiting = (await log_of(app_db, org, endpoint))[-1]
    async with app_db.tenant(org) as session:
        same = await service.send_again(session, acme, endpoint, waiting.id, now=NOW)
        assert same.id == waiting.id and same.next_attempt_at == NOW
        await service.update_endpoint(session, acme, SETTINGS, endpoint, enabled=False)
        with pytest.raises(AccessError) as off:
            await service.send_again(session, acme, endpoint, waiting.id)
        assert off.value.code == "webhook-off"
    assert await worker.run_once(NOW) == 0, "nothing goes to an address that is off"


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://hooks.acme.test/in", "webhook-address"),
        ("https://user:secret@hooks.acme.test/in", "webhook-address"),
        ("https://hooks.acme.test/in#part", "webhook-address"),
        ("https://hooks.acme.test/a b", "webhook-address"),
        ("https://hooks.acme.test/" + "a" * 2000, "webhook-address"),
        ("ftp://hooks.acme.test", "webhook-address"),
        ("hooks.acme.test", "webhook-address"),
        ("https://127.0.0.1/in", "webhook-host"),
        ("https://localhost/in", "webhook-host"),
        ("https://169.254.169.254/latest/meta-data", "webhook-host"),
        ("https://10.0.0.8/in", "webhook-host"),
        ("https://[::1]/in", "webhook-host"),
        ("https://nowhere.invalid/in", "webhook-host"),
    ],
)
async def test_an_address_must_be_a_public_https_one(
    app_db: Database, make_organization: MakeOrganization, make_user: Any, url: str, code: str
) -> None:
    acme = await an_admin(make_organization, make_user)
    strict = SETTINGS.model_copy(update={"integrations_allow_private": False})
    async with app_db.tenant(acme.organization_id) as session:
        with pytest.raises(AccessError) as error:
            await service.create_endpoint(
                session, acme, strict, name="In", url=url, events=["report.ready"]
            )
    assert (error.value.code, error.value.field) == (code, "url")


async def test_what_happens_to_an_interview_and_its_candidate_is_announced(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
    make_hiring: Any,
    make_completed_interview: Any,
) -> None:
    """Through the functions that make the changes, with what is sent for each."""
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    admin = await make_user(org, roles=["org_admin"])
    acme = Actor(admin, org, frozenset(permissions_for(["org_admin"])))
    await listening(app_db, receiver, acme)
    interview_id = scene.interview_id
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, interview_id)
        application_id = interview.application_id
        await workflow.change_status(
            session, acme, application_id, "selected", reason="Clear and careful answers"
        )
    await worker.run_once(datetime.now(UTC))
    assert receiver.events == ["application.status_changed", "candidate.selected"]
    data = receiver.got[1][1]["data"]
    assert data["application_id"] == str(application_id) and data["status"] == "selected"
    assert "Clear and careful" not in json.dumps(receiver.got), "why is for people here to read"

    receiver.got.clear()
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, interview_id)
        for target in ("evaluating", "evaluated"):
            await transition(session, interview, target, target, By.system())
    assert await worker.run_once(datetime.now(UTC)) == 0, "only the ends people care about"


async def test_the_log_is_kept_for_thirty_days(
    app_db: Database,
    admin_engine: AsyncEngine,
    receiver: Receiver,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    class NoBlobs:
        async def delete(self, path: Any) -> None: ...

    acme = await an_admin(make_organization, make_user)
    endpoint = await listening(app_db, receiver, acme)
    await happens(app_db, acme.organization_id)
    await happens(app_db, acme.organization_id)
    [old, new] = await log_of(app_db, acme.organization_id, endpoint)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE webhook_deliveries SET created_at = now() - interval '31 days' "
                "WHERE id = :i"
            ),
            {"i": old.id},
        )
    async with app_db.tenant(acme.organization_id) as session:
        await retention.sweep(session, acme.organization_id, blobs=NoBlobs(), now=datetime.now(UTC))
    assert [r.id for r in await log_of(app_db, acme.organization_id, endpoint)] == [new.id]


async def test_scheduling_and_running_an_interview_is_announced_in_order(
    app_db: Database,
    receiver: Receiver,
    worker: WebhookWorker,
    make_organization: MakeOrganization,
    make_user: Any,
    make_hiring: Any,
) -> None:
    acme = await an_admin(make_organization, make_user)
    hiring = await make_hiring(acme.organization_id)
    await listening(app_db, receiver, acme)
    now = datetime.now(UTC).replace(microsecond=0)
    starts, ends = now + timedelta(days=1), now + timedelta(days=2)
    async with app_db.tenant(acme.organization_id) as session:
        made = await assignment.assign(
            session,
            acme,
            Assignment(
                application_ids=[hiring.application_id],
                template_id=hiring.template_id,
                starts_at=starts,
                expires_at=ends,
            ),
            ResourceScope(acme.user_id, organization_wide=True, team_ids=frozenset()),
            settings=IdentitySettings(hibp_enabled=False),
            now=now,
        )
    interview_id = made.created[0].id
    async with app_db.tenant(acme.organization_id) as session:
        await assignment.reschedule(
            session,
            acme,
            await session.get_one(Interview, interview_id),
            starts_at=starts,
            expires_at=ends + timedelta(days=1),
            reason=None,
            settings=IdentitySettings(hibp_enabled=False),
            now=now,
        )
    async with app_db.tenant(acme.organization_id) as session:
        interview = await session.get_one(Interview, interview_id)
        for target in ("in_progress", "interrupted", "in_progress", "completed"):
            await transition(session, interview, target, target, By.system())
    while await worker.run_once(datetime.now(UTC)):
        pass
    about = [
        body
        for _, body, _ in sorted(receiver.got, key=lambda one: one[2])
        if body["type"].startswith("interview.")
    ]
    assert [body["type"] for body in about] == [
        "interview.created",
        "interview.scheduled",
        "interview.scheduled",
        "interview.started",
        "interview.completed",
    ], "a dropped connection isn't a second start"
    assert about[1]["data"]["expires_at"] == ends.isoformat()
    assert about[2]["data"]["expires_at"] == (ends + timedelta(days=1)).isoformat()
    assert {body["data"]["interview_id"] for body in about} == {str(interview_id)}


def test_every_event_we_offer_is_announced_somewhere() -> None:
    root = Path(hirevion_core.__file__).parent
    announced = {*workflow.STATUS_EVENTS.values(), *lifecycle.ANNOUNCED.values()}
    code = "\n".join(
        path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
        if path.parent.name != "webhooks"
    )
    announced |= {event for event in EVENTS if f'"{event}"' in code}
    announced.add("interview.scheduled")  # `announce_scheduled`, tested above
    assert set(EVENTS) == announced
