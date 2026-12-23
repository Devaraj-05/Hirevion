"""A stream with a thousand resumes (audit Q31 and Q99, ADR-0132): several events at a time, a
vendor's outage waited out in place, and a slow event kept from other consumers while its own is
still working on it."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis

from hirevion_core.ai.types import AiUnavailable
from hirevion_core.documents.consumer import StreamConsumer
from hirevion_core.outbox import stream_name

from .test_stream_consumer_review import publish

pytestmark = pytest.mark.db


async def until(done: Any, seconds: float = 5) -> None:
    async with asyncio.timeout(seconds):
        while not done():
            await asyncio.sleep(0.01)


async def pending(redis: Redis, topic: str) -> int:
    found: Any = await redis.xpending(stream_name(topic), topic)
    return int(found["pending"])


async def test_as_many_events_as_allowed_are_handled_at_a_time(valkey: Redis) -> None:
    topic = f"many-{uuid4().hex[:8]}"
    now = most = done = 0
    slow = asyncio.Event()

    async def handler(organization_id: UUID, payload: dict[str, Any]) -> None:
        nonlocal now, most, done
        first = done + now == 0
        now += 1
        most = max(most, now)
        if first:
            await slow.wait()  # one straggler doesn't hold up the others
        await asyncio.sleep(0.02)
        now -= 1
        done += 1

    for _ in range(12):
        await publish(valkey, topic)
    worker = StreamConsumer(valkey, handler, topic=topic, group=topic, at_once=3)
    stop = asyncio.Event()
    running = asyncio.create_task(worker.run_forever(stop, block_ms=20))
    await until(lambda: done == 11)
    assert most == 3
    slow.set()
    await until(lambda: done == 12)
    stop.set()
    await running
    assert await pending(valkey, topic) == 0


async def test_an_outage_is_waited_out_without_giving_the_event_back(valkey: Redis) -> None:
    topic = f"outage-{uuid4().hex[:8]}"
    tries = 0

    async def handler(organization_id: UUID, payload: dict[str, Any]) -> None:
        nonlocal tries
        tries += 1
        if tries < 3:
            raise AiUnavailable("the vendor answered 429")

    await publish(valkey, topic)
    worker = StreamConsumer(
        valkey,
        handler,
        topic=topic,
        group=topic,
        outages=(AiUnavailable,),
        outage_waits=(0.01, 0.01),
    )
    assert await worker.run_once() == 1
    assert tries == 3 and await pending(valkey, topic) == 0


async def test_an_outage_that_lasts_leaves_the_event_for_later(valkey: Redis) -> None:
    topic = f"down-{uuid4().hex[:8]}"
    tries = 0

    async def handler(organization_id: UUID, payload: dict[str, Any]) -> None:
        nonlocal tries
        tries += 1
        raise AiUnavailable("the vendor answered 503")

    await publish(valkey, topic)
    worker = StreamConsumer(
        valkey, handler, topic=topic, group=topic, outages=(AiUnavailable,), outage_waits=(0.01,)
    )
    assert await worker.run_once() == 0
    assert tries == 2 and await pending(valkey, topic) == 1


async def test_a_stop_ends_the_wait_and_the_event_stays(valkey: Redis) -> None:
    topic = f"stop-{uuid4().hex[:8]}"
    tried = asyncio.Event()

    async def handler(organization_id: UUID, payload: dict[str, Any]) -> None:
        tried.set()
        raise AiUnavailable("the vendor answered 429")

    await publish(valkey, topic)
    worker = StreamConsumer(
        valkey, handler, topic=topic, group=topic, outages=(AiUnavailable,), outage_waits=(60,)
    )
    stop = asyncio.Event()
    running = asyncio.create_task(worker.run_forever(stop, block_ms=20))
    await asyncio.wait_for(tried.wait(), 5)
    stop.set()
    await asyncio.wait_for(running, 2)
    assert await pending(valkey, topic) == 1


async def test_a_slow_event_stays_with_the_consumer_that_works_on_it(valkey: Redis) -> None:
    topic = f"slow-{uuid4().hex[:8]}"
    started: list[str] = []
    release = asyncio.Event()

    def make(name: str) -> StreamConsumer:
        async def handler(organization_id: UUID, payload: dict[str, Any]) -> None:
            started.append(name)
            await release.wait()

        return StreamConsumer(
            valkey, handler, topic=topic, group=topic, consumer=name, retry_idle_ms=300
        )

    first, second = make("first"), make("second")
    await publish(valkey, topic)
    working = asyncio.create_task(first.run_once())
    await until(lambda: started == ["first"])
    await asyncio.sleep(0.9)  # three times as long as an abandoned event waits
    assert await second.run_once() == 0
    release.set()
    assert await working == 1
    assert started == ["first"] and await pending(valkey, topic) == 0


async def test_an_event_of_a_killed_consumer_is_taken_over(valkey: Redis) -> None:
    topic = f"dead-{uuid4().hex[:8]}"
    started: list[str] = []

    async def hang(organization_id: UUID, payload: dict[str, Any]) -> None:
        started.append("first")
        await asyncio.Event().wait()

    async def finish(organization_id: UUID, payload: dict[str, Any]) -> None:
        started.append("second")

    # A second and a half: a claim lasts at least a second, and has to end before this.
    first = StreamConsumer(valkey, hang, topic=topic, group=topic, consumer="a", retry_idle_ms=1500)
    second = StreamConsumer(
        valkey, finish, topic=topic, group=topic, consumer="b", retry_idle_ms=1500
    )
    await publish(valkey, topic)
    # A cancelled task leaves its claim behind, as a killed process does.
    working = asyncio.create_task(first.run_once())
    await until(lambda: started == ["first"])
    working.cancel()
    await asyncio.gather(working, return_exceptions=True)
    assert await second.run_once() == 0  # not yet: it could still be at work
    async with asyncio.timeout(5):
        while not await second.run_once():
            await asyncio.sleep(0.05)
    assert started == ["first", "second"] and await pending(valkey, topic) == 0
