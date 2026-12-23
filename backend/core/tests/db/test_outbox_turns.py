"""Organisations take turns with work that takes minutes (audit Q31 and Q99, ADR-0132)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.outbox import OutboxRelay, _Waiting, publish_event, stream_name, take_turns

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("empty_outbox")]

MakeOrganization = Callable[[str], Awaitable[UUID]]
STREAM = stream_name("documents")


async def ask(db: Database, org: UUID, number: int, **payload: Any) -> None:
    async with db.tenant(org) as session:
        for _ in range(number):
            await publish_event(session, org, "documents", {"action": "process", **payload})


async def out(redis: Redis) -> list[tuple[str, dict[str, Any]]]:
    return [(str(key), fields) for key, fields in await redis.xrange(STREAM)]


async def test_a_newcomer_is_next_although_hundreds_wait(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    big, small = await make_organization("Big"), await make_organization("Small")
    await ask(app_db, big, 60, job_id="a")
    relay = OutboxRelay(relay_db, valkey, turns={"documents": 10})
    assert await relay.run_once() == 10
    assert await relay.run_once() == 0  # no more than there is room for
    await ask(app_db, small, 2, job_id="b")
    # One is finished: its place goes to the newcomer, not to the one that waited longest.
    done, _ = (await out(valkey))[0]
    await valkey.xdel(STREAM, done)
    assert await relay.run_once() == 1
    assert (await out(valkey))[-1][1]["org"] == str(small)


async def test_a_jobs_description_does_not_wait_behind_another_jobs_resumes(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    await ask(app_db, org, 30, lane="job-1:resumes")
    await ask(app_db, org, 1, lane="job-2:jd")
    await OutboxRelay(relay_db, valkey, turns={"documents": 4}).run_once()
    lanes = Counter("job-2" in fields["payload"] for _, fields in await out(valkey))
    assert lanes == {False: 3, True: 1}


async def test_other_topics_go_out_at_once(
    app_db: Database, relay_db: Database, valkey: Redis, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    await ask(app_db, org, 5)
    async with app_db.tenant(org) as session:
        for _ in range(7):
            await publish_event(session, org, "mail", {"n": 1})
    await OutboxRelay(relay_db, valkey, turns={"documents": 2}).run_once()
    assert await valkey.xlen(stream_name("mail")) == 7
    assert await valkey.xlen(STREAM) == 2


def test_turns_even_out_what_is_under_way() -> None:
    waiting = [_Waiting(uuid4(), org, lane) for org, lane in 6 * [("a", "1")] + 3 * [("b", "1")]]
    waiting += [_Waiting(uuid4(), "a", "2")]
    names = {event.id: (event.organization, event.lane) for event in waiting}
    chosen = [names[one] for one in take_turns(waiting, [("a", "1"), ("a", "1")], 5)]
    # B catches up first, then both by turns; A's second job goes before its first.
    assert chosen == [("b", "1"), ("b", "1"), ("a", "2"), ("b", "1"), ("a", "1")]


async def test_waiting_for_a_turn_is_not_a_stuck_outbox(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    await ask(app_db, org, 3)

    async def age() -> float:
        async with admin_engine.connect() as conn:
            found = await conn.scalar(text("SELECT outbox_oldest_seconds FROM platform_health()"))
        return float(found or 0)

    async def change(statement: str) -> None:
        async with admin_engine.begin() as conn:
            await conn.execute(text(statement), {"org": org})

    await change(
        "UPDATE outbox_events SET created_at = now() - interval '20 minutes' "
        "WHERE organization_id = :org"
    )
    assert age is not None and 1100 < await age() < 1300  # nothing moves: it is stuck
    await change(
        "UPDATE outbox_events SET published_at = now() - interval '10 seconds' WHERE id = "
        "(SELECT id FROM outbox_events WHERE organization_id = :org LIMIT 1)"
    )
    assert 5 < await age() < 60  # one just went out: the others wait for their turn
    async with app_db.tenant(org) as session:
        await publish_event(session, org, "mail", {"n": 1})
    await change(
        "UPDATE outbox_events SET created_at = now() - interval '9 minutes' WHERE topic = 'mail'"
    )
    assert 500 < await age() < 600  # mail takes no turns
