"""The transactional outbox and its relay to Valkey Streams (master plan D12).

A service records a domain event with `publish_event()` in the same transaction as the change
it describes, so the event exists exactly when the change commits. `OutboxRelay` then copies
pending events to the stream `hv:events:<topic>` and stamps them published.

Delivery is at least once: after a crash between XADD and the commit, an event is published
again, so consumers de-duplicate on the `id` field. Events from different transactions carry
no ordering guarantee.

Work that takes minutes (reading and screening resumes) is handed out a little at a time, taking
turns (ADR-0132): one organisation's thousand resumes wait in the outbox, not in front of everyone
else's one. The turn goes to the organisation with the least under way, and within it to the job
(or `lane`) with the least.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.audit import canonical_json
from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.models import OutboxEvent

log = logging.getLogger(__name__)

STREAM_PREFIX = "hv:events:"
_TOPIC = re.compile(r"[a-z][a-z0-9_.-]{1,62}")
# The topics that take turns, and how many of their events may be out at a time: enough to keep
# every worker busy between two rounds of the relay, few enough for a new one to be next soon.
# `platform_health()` knows them too (migration 0055).
TURNS: Mapping[str, int] = {"documents": 40, "screening": 40}


def _text(value: Any) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def stream_name(topic: str) -> str:
    """The Valkey stream for `topic`: `interview.completed` -> `hv:events:interview.completed`."""
    if not _TOPIC.fullmatch(topic):
        raise ValueError(f"not a valid event topic: {topic!r}")
    return STREAM_PREFIX + topic


async def publish_event(
    session: AsyncSession,
    organization_id: UUID,
    topic: str,
    payload: Mapping[str, Any],
    key: str | None = None,
) -> UUID:
    """Record an event in the caller's transaction; it is published only if that commits."""
    stream_name(topic)
    canonical_json(payload)  # refuse what jsonb and consumers can't read, now rather than later
    event = OutboxEvent(
        id=uuid7(), organization_id=organization_id, topic=topic, key=key, payload=dict(payload)
    )
    session.add(event)
    await session.flush()
    return event.id


def _stream_fields(event: OutboxEvent) -> dict[str, str]:
    return {
        "id": str(event.id),
        "org": str(event.organization_id),
        "topic": event.topic,
        "key": event.key or "",
        "payload": canonical_json(event.payload).decode("utf-8"),
        "created_at": event.created_at.isoformat(),
    }


def _lane(payload: Mapping[str, Any]) -> str:
    return str(payload.get("lane") or payload.get("job_id") or "")


@dataclass(frozen=True, slots=True)
class _Waiting:
    id: UUID
    organization: str
    lane: str


def take_turns(
    waiting: Sequence[_Waiting], under_way: Sequence[tuple[str, str]], room: int
) -> list[UUID]:
    """The next `room` events, `waiting` being oldest first."""
    organizations = Counter(organization for organization, _ in under_way)
    lanes = Counter(under_way)
    left = list(waiting)
    chosen: list[UUID] = []
    while left and len(chosen) < room:
        # `min` keeps the first of equals: the oldest.
        turn = min(
            left, key=lambda e: (organizations[e.organization], lanes[e.organization, e.lane])
        )
        left.remove(turn)
        chosen.append(turn.id)
        organizations[turn.organization] += 1
        lanes[turn.organization, turn.lane] += 1
    return chosen


class OutboxRelay:
    """Publishes pending outbox events; run it with the relay role's `Database`.

    Several relays may run at once: each claims a batch with FOR UPDATE SKIP LOCKED.
    """

    def __init__(
        self,
        db: Database,
        redis: Redis,
        batch: int = 100,
        maxlen: int = 100_000,
        turns: Mapping[str, int] = TURNS,
    ) -> None:
        self.db = db
        self.redis = redis
        self.batch = batch
        self.maxlen = maxlen
        self.turns = turns

    async def run_once(self) -> int:
        """Publish up to one batch, and what there is room for of the topics that take turns;
        returns how many events were published."""
        published = await self._claim_and_publish(None)
        for topic, most in self.turns.items():
            chosen = await self._next(topic, most)
            if chosen:
                published += await self._claim_and_publish(chosen)
        return published

    async def _next(self, topic: str, most: int) -> list[UUID]:
        """Whose turn it is. A handled event leaves its stream, so what is in it is under way."""
        stream = stream_name(topic)
        room = most - int(await self.redis.xlen(stream))
        if room <= 0:
            return []
        lane = func.coalesce(
            OutboxEvent.payload["lane"].astext, OutboxEvent.payload["job_id"].astext, ""
        )
        place = func.row_number().over(
            partition_by=(OutboxEvent.organization_id, lane),
            order_by=(OutboxEvent.created_at, OutboxEvent.id),
        )
        queued = (
            select(
                OutboxEvent.id,
                OutboxEvent.organization_id,
                OutboxEvent.created_at,
                lane.label("lane"),
                place.label("place"),
            )
            .where(OutboxEvent.topic == topic, OutboxEvent.published_at.is_(None))
            .subquery()
        )
        async with self.db.unscoped() as session:
            rows = await session.execute(
                select(queued.c.id, queued.c.organization_id, queued.c.lane)
                .where(queued.c.place <= room)
                .order_by(queued.c.created_at, queued.c.id)
            )
            waiting = [_Waiting(row.id, str(row.organization_id), row.lane) for row in rows]
        if not waiting:
            return []
        under_way = []
        for _, raw in await self.redis.xrange(stream, count=most) or []:
            fields = {_text(key): _text(value) for key, value in (raw or {}).items()}
            with suppress(KeyError, ValueError, AttributeError):  # unreadable: its reader's to say
                under_way.append((fields["org"], _lane(json.loads(fields["payload"]))))
        return take_turns(waiting, under_way, room)

    async def _claim_and_publish(self, chosen: Sequence[UUID] | None) -> int:
        """Publishes the events chosen, or the oldest ones of the topics that take no turns."""
        wanted = (
            OutboxEvent.topic.not_in(list(self.turns))
            if chosen is None
            else OutboxEvent.id.in_(chosen)
        )
        claimed: list[UUID] = []
        try:
            async with self.db.unscoped() as session:
                events = (
                    await session.scalars(
                        select(OutboxEvent)
                        .where(OutboxEvent.published_at.is_(None), wanted)
                        .order_by(OutboxEvent.created_at)
                        .limit(self.batch)
                        .with_for_update(skip_locked=True)
                    )
                ).all()
                claimed = [event.id for event in events]
                if not events:
                    return 0
                await self._publish(events)
                now = datetime.now(UTC)
                for event in events:
                    event.published_at = now
                    event.attempts += 1
                return len(events)
        except RedisError:
            # The claim rolled back, so the events stay pending; count the failed attempt.
            await self._count_failed_attempt(claimed)
            raise

    async def run_forever(self, stop: asyncio.Event, poll: float = 0.5) -> None:
        """Publish until `stop` is set, waiting `poll` seconds whenever the outbox is drained."""
        while not stop.is_set():
            try:
                published = await self.run_once()
            except Exception:
                log.exception("Publishing outbox events failed; retrying in %.1fs", poll)
                published = 0
            if published < self.batch:
                with suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), poll)

    async def _publish(self, events: Sequence[OutboxEvent]) -> None:
        async with self.redis.pipeline(transaction=False) as pipe:
            for event in events:
                pipe.xadd(
                    stream_name(event.topic),
                    _stream_fields(event),  # type: ignore[arg-type]
                    maxlen=self.maxlen,
                    approximate=True,
                )
            await pipe.execute()

    async def _count_failed_attempt(self, claimed: Sequence[UUID]) -> None:
        if not claimed:
            return
        async with self.db.unscoped() as session:
            await session.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id.in_(claimed), OutboxEvent.published_at.is_(None))
                .values(attempts=OutboxEvent.attempts + 1)
            )
