"""Emails to candidates over HTTP (ADR-0121): one private email each, what the preview promises,
nothing twice, a decision with its email, a time that can be cancelled, and what became of each."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.db.session import Database
from hirevion_core.governance import dsr
from hirevion_core.mail.consumer import MailConsumer
from hirevion_core.mail.deliveries import DeliveryEvent, apply, reference
from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.mail.smtp import RecipientRefused
from hirevion_core.messages import stopping
from hirevion_core.messages.scheduler import MessageScheduler
from hirevion_core.outbox import OutboxRelay

pytestmark = pytest.mark.db

TEXT = {
    "subject": "About {{job}}",
    "body": "Hello {{first_name}},\n\nThank you.\n\n{{sender}}, {{company}}",
}
Add = Callable[..., Awaitable[UUID]]


class Postbox:
    """Takes every email; refuses the addresses it is told don't exist."""

    def __init__(self, *gone: str) -> None:
        self.gone = set(gone)
        self.sent: list[tuple[str, RenderedMail]] = []

    async def send(self, to: str, mail: RenderedMail) -> str | None:
        if to in self.gone:
            raise RecipientRefused("550 5.1.1 No such user")
        self.sent.append((to, mail))
        return f"PROVIDER-{mail.reference}"


@pytest.fixture
async def scene(make_organization: Any, make_hiring: Any) -> Any:
    return await make_hiring(await make_organization("Acme"))


@pytest.fixture
async def recruiter(signed_in: Any, scene: Any) -> AsyncClient:
    client: AsyncClient = await signed_in(scene.organization_id, scene.recruiter_id)
    return client


@pytest.fixture
def add(admin_engine: AsyncEngine, scene: Any, make_hiring: Any) -> Add:
    """One more candidate for the scene's job."""

    async def make(name: str, **more: Any) -> UUID:
        other = await make_hiring(
            scene.organization_id,
            recruiter_id=scene.recruiter_id,
            candidate_name=name,
            template_id=scene.template_id,
            **more,
        )
        async with admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE applications SET job_id = :job WHERE id = :id"),
                {"job": scene.job_id, "id": other.application_id},
            )
        return UUID(str(other.application_id))

    return make


async def post(client: AsyncClient, people: list[UUID], ok: int = 201, **more: Any) -> Any:
    body = {"application_ids": [str(p) for p in people], **TEXT, **more}
    answer = await client.post("/api/v1/messages", json=body)
    assert answer.status_code == ok, answer.text
    return answer.json()


async def preview(client: AsyncClient, people: list[UUID], **more: Any) -> Any:
    body = {"application_ids": [str(p) for p in people], **TEXT, **more}
    answer = await client.post("/api/v1/messages/preview", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def deliver(
    app_db: Database, relay_db: Database, valkey: Redis, *gone: str
) -> list[tuple[str, RenderedMail]]:
    """What the mail queue then does with everything waiting."""
    box = Postbox(*gone)
    relay = OutboxRelay(relay_db, valkey)
    while await relay.run_once():
        pass
    consumer = MailConsumer(valkey, box, db=app_db, settings=load_mail_settings())
    while await consumer.run_once():
        pass
    return box.sent


async def status(admin_engine: AsyncEngine, application_id: UUID, value: str) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET hiring_status = :s WHERE id = :id"),
            {"s": value, "id": application_id},
        )


async def address_of(admin_engine: AsyncEngine, application_id: UUID) -> str:
    async with admin_engine.connect() as conn:
        return str(
            await conn.scalar(
                text(
                    "SELECT c.email FROM candidates c JOIN applications a ON a.candidate_id = c.id "
                    "WHERE a.id = :id"
                ),
                {"id": application_id},
            )
        )


@pytest.mark.usefixtures("empty_outbox")
async def test_each_gets_one_private_email_just_as_the_preview_showed_it(
    recruiter: AsyncClient,
    scene: Any,
    add: Add,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    audit_count: Any,
) -> None:
    asha, ravi = scene.application_id, await add("Ravi Kumar")
    nobody = await add("Meera Iyer", candidate_email=None)
    shown = await preview(recruiter, [asha, ravi, nobody], show=str(ravi))
    assert [(r["name"], r["skip"]) for r in shown["recipients"]] == [
        ("Asha Rao", None),
        ("Ravi Kumar", None),
        ("Meera Iyer", "no_address"),
    ]
    assert shown["subject"] == "About Backend Engineer"
    assert shown["text"] == "Hello Ravi,\n\nThank you.\n\nTest User, Acme"

    sent = await post(recruiter, [asha, ravi, nobody])
    assert sent["counts"] == {"waiting": 2, "skipped": 1}
    out = await deliver(app_db, relay_db, valkey)
    letters = {to: mail for to, mail in out}
    assert len(out) == 2 and set(letters) == {
        await address_of(admin_engine, asha),
        await address_of(admin_engine, ravi),
    }
    theirs = letters[shown["to"]]
    assert theirs.subject == shown["subject"] and shown["text"] in theirs.text
    # Nobody is told about anybody else.
    for to, mail in out:
        others = set(letters) - {to}
        assert not any(o in mail.text + mail.html + str(mail.headers) for o in others)
        assert mail.headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert "/api/v1/mail/preferences/" in mail.headers["List-Unsubscribe"]

    after = (await recruiter.get(f"/api/v1/messages/{sent['id']}")).json()
    assert after["counts"] == {"sent": 2, "skipped": 1}
    row = next(i for i in after["items"] if i["name"] == "Ravi Kumar")
    assert (row["status"], row["text"], bool(row["sent_at"])) == ("sent", shown["text"], True)
    row = next(i for i in after["items"] if i["name"] == "Meera Iyer")
    assert (row["status"], row["reason"], row["text"]) == ("skipped", "no_address", "")

    [listed] = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/messages")).json()["items"]
    assert (listed["id"], listed["counts"]) == (sent["id"], {"sent": 2, "skipped": 1})
    assert listed["created_by_name"] == "Test User"
    assert await audit_count(scene.organization_id, "candidate.messages_sent") == 1
    async with admin_engine.connect() as conn:
        details = json.dumps(
            await conn.scalar(
                text(
                    "SELECT details FROM audit_logs WHERE action = 'candidate.messages_sent' "
                    "AND organization_id = :o"
                ),
                {"o": scene.organization_id},
            )
        )
    assert "Asha" not in details and "Thank you" not in details  # how many, not whom or what


async def test_nobody_gets_the_same_message_twice(
    recruiter: AsyncClient, scene: Any, add: Add
) -> None:
    asha, ravi = scene.application_id, await add("Ravi Kumar")
    await post(recruiter, [asha])
    shown = await preview(recruiter, [asha, ravi])
    assert [r["skip"] for r in shown["recipients"]] == ["already_sent", None]
    assert shown["recipients"][0]["sent_before"]
    again = await post(recruiter, [asha, ravi])
    assert again["counts"] == {"waiting": 1, "skipped": 1}
    refused = await post(recruiter, [asha], ok=409)
    assert refused["code"] == "nobody-to-email"
    # Another text is another message, and the same one goes again when asked for.
    await post(recruiter, [asha], body="Something else for {{name}}")
    assert (await post(recruiter, [asha], again=True))["counts"] == {"waiting": 1}
    # Two people pressing Send at once: one email.
    meera = await add("Meera Iyer")
    body = {"application_ids": [str(meera)], **TEXT}
    answers = await asyncio.gather(
        *(recruiter.post("/api/v1/messages", json=body) for _ in range(4))
    )
    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409]


async def test_a_retried_request_sends_nothing_new(recruiter: AsyncClient, scene: Any) -> None:
    body = {"application_ids": [str(scene.application_id)], **TEXT}
    key = {"Idempotency-Key": "send-once-0001"}
    first = await recruiter.post("/api/v1/messages", json=body, headers=key)
    second = await recruiter.post("/api/v1/messages", json=body, headers=key)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"body": "Hello {{salary}}"}, "unknown-field"),
        ({"subject": " "}, "message-empty"),
        ({"send_at": "2099-01-01T10:00:00Z"}, "too-far-ahead"),
        ({"send_at": "2026-12-30T10:00:00"}, "invalid-time"),
        ({"template_id": "0190b5a0-0000-7000-8000-000000000001"}, "template-not-found"),
    ],
)
async def test_a_message_that_isn_t_right_is_refused(
    recruiter: AsyncClient, scene: Any, change: dict[str, Any], code: str
) -> None:
    body = {"application_ids": [str(scene.application_id)], **TEXT, **change}
    answer = await recruiter.post("/api/v1/messages", json=body)
    assert answer.status_code in (404, 422) and answer.json()["code"] == code, answer.text


async def test_the_organisation_keeps_its_own_texts_and_their_versions(
    recruiter: AsyncClient, scene: Any, audit_count: Any
) -> None:
    listed = (await recruiter.get("/api/v1/message-templates")).json()
    assert listed["items"] == []
    assert [d["purpose"] for d in listed["defaults"]] == [
        "general",
        "shortlisted",
        "selected",
        "rejected",
    ]
    assert "first_name" in listed["fields"]
    made = await recruiter.post(
        "/api/v1/message-templates", json={"purpose": "rejected", "name": "Kind no", **TEXT}
    )
    assert made.status_code == 201, made.text
    template = made.json()
    taken = await recruiter.post(
        "/api/v1/message-templates", json={"purpose": "general", "name": "KIND NO", **TEXT}
    )
    assert (taken.status_code, taken.json()["code"]) == (409, "name-taken")
    path = f"/api/v1/message-templates/{template['id']}"
    broken = await recruiter.put(path, json={**TEXT, "name": "Kind no", "body": "{{nope}}"})
    assert (broken.status_code, broken.json()["code"]) == (422, "unknown-field")
    sent = await post(recruiter, [scene.application_id], template_id=template["id"])
    changed = await recruiter.put(path, json={**TEXT, "name": "Kind no", "body": "Dear {{name}}"})
    assert (changed.json()["version"], changed.json()["body"]) == (2, "Dear {{name}}")
    versions = (await recruiter.get(f"{path}/versions")).json()
    assert [(v["version"], v["body"]) for v in versions] == [
        (2, "Dear {{name}}"),
        (1, TEXT["body"]),
    ]
    # A new wording isn't a new message to somebody who has had it.
    shown = await preview(
        recruiter, [scene.application_id], template_id=template["id"], body="Dear {{name}}"
    )
    assert shown["recipients"][0]["skip"] == "already_sent"
    assert (await recruiter.delete(path)).status_code == 204
    assert (await recruiter.get("/api/v1/message-templates")).json()["items"] == []
    kept = (await recruiter.get(f"/api/v1/messages/{sent['id']}")).json()
    assert (kept["template_name"], kept["body"]) == ("Kind no", TEXT["body"])
    for action in ("created", "updated", "archived"):
        assert await audit_count(scene.organization_id, f"message_template.{action}") == 1


@pytest.mark.usefixtures("empty_outbox")
async def test_a_decision_goes_with_its_email_or_without_and_can_be_told_later(
    recruiter: AsyncClient, scene: Any, add: Add, admin_engine: AsyncEngine
) -> None:
    asha, ravi, meera = scene.application_id, await add("Ravi"), await add("Meera")
    for person in (asha, ravi, meera):
        async with admin_engine.begin() as conn:
            await conn.execute(
                text("UPDATE applications SET stage = 'ranked' WHERE id = :id"), {"id": person}
            )
    path = f"/api/v1/jobs/{scene.job_id}/applications/actions"
    told = await recruiter.post(
        path,
        json={
            "application_ids": [str(asha)],
            "action": "reject",
            "reason": "SECRET REASON",
            "email": TEXT,
        },
    )
    assert told.status_code == 200, told.text
    assert (told.json()["email"]["recipients"], told.json()["email"]["skipped"]) == (1, 0)
    batch = (await recruiter.get(f"/api/v1/messages/{told.json()['email']['batch_id']}")).json()
    assert batch["purpose"] == "rejected" and "SECRET" not in json.dumps(batch)

    untold = await recruiter.post(
        path, json={"application_ids": [str(ravi)], "action": "reject", "reason": "No"}
    )
    assert untold.json()["email"] is None
    await recruiter.post(path, json={"application_ids": [str(meera)], "action": "shortlist"})
    waiting = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/not-told")).json()
    assert waiting["rejected"] == {"count": 1, "application_ids": [str(ravi)]}
    assert waiting["shortlisted"] == {"count": 1, "application_ids": [str(meera)]}
    assert waiting["selected"]["count"] == 0

    # Told later, together; somebody about whom that isn't decided is left out.
    later = await post(recruiter, [ravi, meera], purpose="rejected")
    assert {i["name"]: i["reason"] for i in later["items"]} == {
        "Ravi": None,
        "Meera": "not_decided",
    }
    waiting = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/not-told")).json()
    assert waiting["rejected"]["count"] == 0

    # Shortlisted after all: the new decision hasn't been told, and the old "no" was.
    back = await recruiter.post(
        path, json={"application_ids": [str(asha)], "action": "shortlist", "reason": "Yes"}
    )
    assert back.status_code == 200
    waiting = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/not-told")).json()
    assert str(asha) in waiting["shortlisted"]["application_ids"]
    # And rejected once more is a new decision, with an email of its own.
    again = await recruiter.post(
        f"/api/v1/applications/{asha}/hiring-status",
        json={"status": "rejected", "reason": "No", "email": TEXT},
    )
    assert again.status_code == 200, again.text
    assert (again.json()["status"], again.json()["email"]["recipients"]) == ("rejected", 1)


async def test_an_email_that_can_t_be_sent_doesn_t_undo_the_decision(
    recruiter: AsyncClient, scene: Any, add: Add
) -> None:
    nobody = await add("Meera Iyer", candidate_email=None)
    path = f"/api/v1/applications/{nobody}/hiring-status"
    answer = await recruiter.post(path, json={"status": "rejected", "reason": "No", "email": TEXT})
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "rejected"
    assert answer.json()["email"] == {"batch_id": None, "recipients": 0, "skipped": 1}
    # A text with a mistake does: nothing has happened until it is put right.
    path = f"/api/v1/applications/{scene.application_id}/hiring-status"
    answer = await recruiter.post(
        path,
        json={"status": "rejected", "reason": "No", "email": {**TEXT, "body": "{{nope}}"}},
    )
    assert (answer.status_code, answer.json()["code"]) == (422, "unknown-field")
    state = (await recruiter.get(f"/api/v1/applications/{scene.application_id}/hiring")).json()
    assert state["status"] != "rejected"
    answer = await recruiter.post(path, json={"status": "on_hold", "reason": "Wait", "email": TEXT})
    assert (answer.status_code, answer.json()["code"]) == (422, "no-email-for-status")


@pytest.mark.usefixtures("empty_outbox")
async def test_a_message_waits_for_its_time_and_goes_only_if_the_decision_stands(
    recruiter: AsyncClient,
    scene: Any,
    add: Add,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    audit_count: Any,
) -> None:
    people = [scene.application_id, await add("Ravi"), await add("Meera"), await add("Zoya")]
    people.append(await add("Nila"))
    for person in people:
        await status(admin_engine, person, "rejected")
    at = datetime.now(UTC) + timedelta(hours=20)
    first = [*people[:3], people[4]]
    sent = await post(recruiter, first, purpose="rejected", send_at=at.isoformat())
    alone = await post(recruiter, people[3:4], purpose="rejected", send_at=at.isoformat())
    assert sent["counts"] == {"scheduled": 4}
    # Not told yet, but it is on its way: nobody is asked to tell them again.
    waiting = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/not-told")).json()
    assert waiting["rejected"]["count"] == 0

    stopped = await recruiter.post(f"/api/v1/messages/{alone['id']}/cancel")
    assert stopped.json()["counts"] == {"cancelled": 1}
    again = await recruiter.post(f"/api/v1/messages/{alone['id']}/cancel")
    assert (again.status_code, again.json()["code"]) == (409, "already-sent")
    assert await audit_count(scene.organization_id, "candidate.messages_cancelled") == 1

    scheduler = MessageScheduler(app_db, load_mail_settings())
    assert await scheduler.run_once() == 0
    await status(admin_engine, people[1], "shortlisted")  # the decision changed
    for value in ("shortlisted", "rejected"):  # and one there and back, which is a new one
        decided = await recruiter.post(
            f"/api/v1/applications/{people[4]}/hiring-status",
            json={"status": value, "reason": "Another look"},
        )
        assert decided.status_code == 200, decided.text
    async with admin_engine.begin() as conn:  # and one left no address
        await conn.execute(
            text(
                "UPDATE candidates SET email = NULL WHERE id = "
                "(SELECT candidate_id FROM applications WHERE id = :id)"
            ),
            {"id": people[2]},
        )
    # Two workers at once send it once.
    done = await asyncio.gather(*(scheduler.run_once(at + timedelta(minutes=1)) for _ in range(3)))
    assert sum(done) == 1
    out = await deliver(app_db, relay_db, valkey)
    assert [to for to, _ in out] == [await address_of(admin_engine, people[0])]
    after = (await recruiter.get(f"/api/v1/messages/{sent['id']}")).json()
    assert {i["name"]: (i["status"], i["reason"]) for i in after["items"]} == {
        "Asha Rao": ("sent", None),
        "Ravi": ("cancelled", "decision_changed"),
        "Meera": ("cancelled", "no_address"),
        "Nila": ("cancelled", "decision_changed"),
    }
    waiting = (await recruiter.get(f"/api/v1/jobs/{scene.job_id}/not-told")).json()
    assert str(people[4]) in waiting["rejected"]["application_ids"]


@pytest.mark.usefixtures("empty_outbox")
async def test_a_bounce_is_shown_and_stops_the_address_until_somebody_clears_it(
    recruiter: AsyncClient,
    scene: Any,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    audit_count: Any,
) -> None:
    asha = scene.application_id
    address = await address_of(admin_engine, asha)
    opens = datetime.now(UTC) + timedelta(days=2)
    booked = await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(asha),
            "starts_at": opens.isoformat(),
            "expires_at": (opens + timedelta(days=1)).isoformat(),
        },
    )
    assert booked.status_code == 201, booked.text
    await deliver(app_db, relay_db, valkey, address)
    path = f"/api/v1/applications/{asha}/emails"
    [email] = (await recruiter.get(path)).json()["items"]
    assert (email["kind"], email["status"], email["detail"]) == (
        "invitation",
        "bounced",
        "550 5.1.1 No such user",
    )
    emails = (await recruiter.get(path)).json()
    assert [b["reason"] for b in emails["blocks"]] == ["bounced"]
    # The interview says so as well.
    interview = (await recruiter.get(f"/api/v1/interviews/{booked.json()['id']}")).json()
    assert [i["delivery_status"] for i in interview["invitations"]] == ["bounced"]

    shown = await preview(recruiter, [asha])
    assert shown["recipients"][0]["skip"] == "undeliverable"
    cleared = await recruiter.post(f"{path}/retry-address")
    assert cleared.json()["blocks"] == []
    assert (await recruiter.post(f"{path}/retry-address")).status_code == 409
    assert await audit_count(scene.organization_id, "candidate.address_retried") == 1
    # One more try, which bounces as well: what didn't reach them may be sent again.
    await post(recruiter, [asha])
    await deliver(app_db, relay_db, valkey, address)
    states = [e["status"] for e in (await recruiter.get(path)).json()["items"]]
    assert states.count("bounced") == 2
    assert (await recruiter.post(f"{path}/retry-address")).status_code == 200
    assert (await post(recruiter, [asha]))["counts"] == {"waiting": 1}
    assert [to for to, _ in await deliver(app_db, relay_db, valkey)] == [address]


@pytest.mark.usefixtures("empty_outbox")
async def test_reports_come_late_twice_and_in_any_order(
    recruiter: AsyncClient,
    scene: Any,
    add: Add,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
) -> None:
    ravi = await add("Ravi")
    sent = await post(recruiter, [scene.application_id, ravi])
    out = dict(await deliver(app_db, relay_db, valkey))
    asha_at = await address_of(admin_engine, scene.application_id)
    ravi_at = await address_of(admin_engine, ravi)

    async def states() -> dict[str, str]:
        found = (await recruiter.get(f"/api/v1/messages/{sent['id']}")).json()
        return {i["name"]: i["status"] for i in found["items"]}

    ours = out[asha_at].reference
    assert await apply(app_db, DeliveryEvent("delivered", f"<{ours}@x.test>", recipient=asha_at))
    # By the provider's own id alone, before the organisation is known.
    theirs = f"PROVIDER-{out[ravi_at].reference}"
    assert await apply(app_db, DeliveryEvent("delayed", provider_id=theirs, detail="421 later"))
    assert await states() == {"Asha Rao": "delivered", "Ravi": "sent"}
    for _ in range(2):
        await apply(app_db, DeliveryEvent("bounced", ours, recipient=asha_at, permanent=False))
        await apply(app_db, DeliveryEvent("delivered", ours))
    assert (await states())["Asha Rao"] == "bounced"
    emails = (await recruiter.get(f"/api/v1/applications/{scene.application_id}/emails")).json()
    assert emails["blocks"] == []  # a full mailbox: next time may work

    # About nobody of ours, or about somebody else: nothing happens.
    assert not await apply(app_db, DeliveryEvent("bounced", None, provider_id="unknown"))
    assert not await apply(app_db, DeliveryEvent("bounced", "x" * 32))
    stranger = reference(scene.organization_id, scene.job_id)
    assert not await apply(app_db, DeliveryEvent("bounced", stranger, permanent=True))
    assert not await apply(
        app_db,
        DeliveryEvent("bounced", out[ravi_at].reference, recipient="other@x.test", permanent=True),
    )
    assert (await states())["Ravi"] == "sent"


@pytest.mark.usefixtures("empty_outbox")
async def test_a_candidate_stops_messages_with_the_link_and_still_hears_of_interviews(
    recruiter: AsyncClient,
    api: FastAPI,
    client_for: Any,
    scene: Any,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
) -> None:
    await post(recruiter, [scene.application_id])
    [(_, mail)] = await deliver(app_db, relay_db, valkey)
    link = mail.headers["List-Unsubscribe"].strip("<>")
    token = link.split("/preferences/")[1].split("/")[0]
    assert token in mail.text and str(scene.candidate_id) not in link
    visitor: AsyncClient = client_for(api)
    path = f"/api/v1/mail/preferences/{token}"
    assert (await visitor.get(path)).json() == {"company": "Acme", "stopped": False}
    # As a mail program's own button sends it.
    stopped = await visitor.post(
        f"{path}/stop",
        content="List-Unsubscribe=One-Click",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert stopped.json() == {"company": "Acme", "stopped": True}
    shown = await preview(recruiter, [scene.application_id], again=True)
    assert shown["recipients"][0]["skip"] == "stopped"
    # A recruiter can't undo it; the candidate can.
    emails = f"/api/v1/applications/{scene.application_id}/emails"
    assert [b["reason"] for b in (await recruiter.get(emails)).json()["blocks"]] == ["unsubscribed"]
    assert (await recruiter.post(f"{emails}/retry-address")).status_code == 409
    opens = datetime.now(UTC) + timedelta(days=2)
    await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(scene.application_id),
            "starts_at": opens.isoformat(),
            "expires_at": (opens + timedelta(days=1)).isoformat(),
        },
    )
    [(_, invitation)] = await deliver(app_db, relay_db, valkey)
    assert "interview" in invitation.subject.lower() and not invitation.headers
    assert (await visitor.post(f"{path}/resume")).json()["stopped"] is False
    assert (await preview(recruiter, [scene.application_id]))["recipients"][0]["skip"] != "stopped"

    # Somebody else's link can't be made up.
    settings = load_mail_settings()
    good = stopping.token(settings, scene.organization_id, scene.candidate_id)
    assert good == token
    for wrong in (good[:-2] + "AA", good[:10], "x", good + "AAAA", "é"):
        answer = await visitor.get(f"/api/v1/mail/preferences/{wrong}")
        assert (answer.status_code, answer.json()["code"]) == (404, "link-not-found")


async def test_only_people_who_manage_the_candidates_they_reach_can_write_to_them(
    recruiter: AsyncClient,
    scene: Any,
    signed_in: Any,
    make_user: Any,
    make_organization: Any,
    make_hiring: Any,
    admin_engine: AsyncEngine,
) -> None:
    sent = await post(recruiter, [scene.application_id])
    body = {"application_ids": [str(scene.application_id)], **TEXT}
    manager = await signed_in(
        scene.organization_id, await make_user(scene.organization_id, roles=["hiring_manager"])
    )
    assert (await manager.post("/api/v1/messages", json=body)).status_code == 403
    assert (await manager.get(f"/api/v1/messages/{sent['id']}")).status_code == 200
    limited_id = await make_user(scene.organization_id, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": limited_id}
        )
    limited = await signed_in(scene.organization_id, limited_id)
    elsewhere = await make_hiring(await make_organization("Beta"))
    stranger = await signed_in(elsewhere.organization_id, elsewhere.recruiter_id)
    for client in (limited, stranger):
        assert (await client.post("/api/v1/messages", json=body)).status_code == 404
        assert (await client.post("/api/v1/messages/preview", json=body)).status_code == 404
        assert (await client.get(f"/api/v1/messages/{sent['id']}")).status_code == 404
        assert (await client.post(f"/api/v1/messages/{sent['id']}/cancel")).status_code == 404
        for path in (
            f"/api/v1/applications/{scene.application_id}/emails",
            f"/api/v1/jobs/{scene.job_id}/messages",
            f"/api/v1/jobs/{scene.job_id}/not-told",
        ):
            assert (await client.get(path)).status_code == 404


async def test_an_organisation_has_a_daily_limit(
    recruiter: AsyncClient, api: FastAPI, scene: Any, add: Add
) -> None:
    api.state.mail = load_mail_settings().model_copy(update={"candidate_mail_per_day": 2})
    people = [scene.application_id, await add("Ravi"), await add("Meera")]
    refused = await post(recruiter, people, ok=409)
    assert refused["code"] == "daily-limit" and "2 more" in refused["title"]
    await post(recruiter, people[:2])
    assert (await post(recruiter, people[2:], ok=409))["code"] == "daily-limit"


@pytest.mark.usefixtures("empty_outbox")
async def test_a_deleted_candidate_s_emails_go_with_them_and_none_is_sent_afterwards(
    recruiter: AsyncClient,
    scene: Any,
    add: Add,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
) -> None:
    ravi = await add("Ravi")
    both = await post(recruiter, [scene.application_id, ravi])
    alone = await post(recruiter, [scene.application_id], body="Dear Asha, about your mother")

    class NoFiles:
        async def delete(self, path: Any) -> None: ...

        async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
            return 0

    actor = Actor(scene.recruiter_id, scene.organization_id, frozenset())
    async with app_db.tenant(scene.organization_id) as session:
        bundle = await dsr.export_bundle(session, actor, scene.candidate_id, now=datetime.now(UTC))
    assert len(bundle["tables"]["candidate_messages"]) == 2
    assert len(bundle["tables"]["mail_deliveries"]) == 2
    async with app_db.tenant(scene.organization_id) as session:
        await dsr.erase(session, actor, scene.candidate_id, blobs=NoFiles())
    out = await deliver(app_db, relay_db, valkey)
    assert [to for to, _ in out] == [await address_of(admin_engine, ravi)]
    left = (await recruiter.get(f"/api/v1/messages/{both['id']}")).json()
    assert [i["name"] for i in left["items"]] == ["Ravi"]
    async with admin_engine.connect() as conn:
        kept = await conn.scalar(
            text("SELECT count(*) FROM message_batches WHERE id = :id"), {"id": alone["id"]}
        )
    assert kept == 0


@pytest.mark.usefixtures("empty_outbox")
async def test_a_wrong_address_is_put_right_and_the_sign_in_starts_over_there(
    recruiter: AsyncClient,
    scene: Any,
    add: Add,
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    audit_count: Any,
) -> None:
    asha, ravi = scene.application_id, await add("Ravi")
    old, theirs = await address_of(admin_engine, asha), await address_of(admin_engine, ravi)
    opens = datetime.now(UTC) + timedelta(days=2)
    booked = await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(asha),
            "starts_at": opens.isoformat(),
            "expires_at": (opens + timedelta(days=1)).isoformat(),
        },
    )
    interview = booked.json()["id"]
    await deliver(app_db, relay_db, valkey, old)
    async with admin_engine.begin() as conn:  # they had signed up before the address went dead
        await conn.execute(
            text(
                "UPDATE candidate_accounts SET status = 'active', password_hash = 'x' "
                "WHERE candidate_id = :c"
            ),
            {"c": scene.candidate_id},
        )
    path = f"/api/v1/applications/{asha}/emails/address"
    for address, status_code, code in (
        ("asha", 422, "invalid-email"),
        ("asha@localhost", 422, "invalid-email"),
        ("Asha <asha@new.example.test>", 422, "invalid-email"),
        ("a@x.test, b@x.test", 422, "invalid-email"),
        (old.upper(), 409, "same-email"),
        (theirs, 409, "email-taken"),
    ):
        answer = await recruiter.put(path, json={"email": address})
        assert (answer.status_code, answer.json()["code"]) == (status_code, code), address
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'in_progress' WHERE id = :i"), {"i": interview}
        )
    answer = await recruiter.put(path, json={"email": "asha@new.example.test"})
    assert (answer.status_code, answer.json()["code"]) == (409, "interview-live")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'invited' WHERE id = :i"), {"i": interview}
        )
    answer = await recruiter.put(path, json={"email": " asha@new.example.test "})
    assert answer.status_code == 200, answer.text
    assert (answer.json()["address"], answer.json()["blocks"]) == ("asha@new.example.test", [])
    async with admin_engine.connect() as conn:
        account = (
            await conn.execute(
                text(
                    "SELECT email, status, password_hash FROM candidate_accounts "
                    "WHERE candidate_id = :c"
                ),
                {"c": scene.candidate_id},
            )
        ).one()
    assert tuple(account) == ("asha@new.example.test", "invited", None)
    assert await audit_count(scene.organization_id, "candidate.address_changed") == 1
    found = await recruiter.post("/api/v1/candidates/search", json={"words": "asha@new"})
    assert [item["id"] for item in found.json()["items"]] == [str(scene.candidate_id)]
    # The next email goes there.
    await post(recruiter, [asha])
    assert [to for to, _ in await deliver(app_db, relay_db, valkey)] == ["asha@new.example.test"]


async def test_a_decision_s_email_can_be_read_before_it_is_made(
    recruiter: AsyncClient, scene: Any, add: Add
) -> None:
    nobody = await add("Meera Iyer", candidate_email=None)
    people = [scene.application_id, nobody]
    shown = await preview(recruiter, people, purpose="rejected", deciding=True)
    assert [r["skip"] for r in shown["recipients"]] == [None, "no_address"]
    assert shown["text"].startswith("Hello Asha")
    shown = await preview(recruiter, people, purpose="rejected")
    assert [r["skip"] for r in shown["recipients"]] == ["not_decided", "not_decided"]
