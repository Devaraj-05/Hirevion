"""The proctoring engine against the database (SP-14): the session and its pinned policy,
idempotent and gap-tracked batches, episodes, severity, evidence, heartbeats, what the server
observes, nudges and the alerts on the realtime stream."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.interview_session import realtime
from hirevion_core.interview_session.conductor import hot_key
from hirevion_core.models import ProctorEvent, ProctorEvidence, ProctorSession
from hirevion_core.models.proctoring import MAX_DURATION_MS
from hirevion_core.proctoring import gaze, nudges
from hirevion_core.proctoring.normaliser import Incoming
from hirevion_core.proctoring.service import ProctorEngine, Snapshot

from .test_interviews_schema import insert_interview

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
T0 = datetime(2026, 10, 12, 5, 0, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> datetime:
        self.now += timedelta(seconds=seconds)
        return self.now


class FakeUploads:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def upload_url(
        self, organization_id: UUID, path: Any, expires: timedelta = timedelta(0)
    ) -> str:
        self.paths.append(str(path))
        return f"https://storage.example/{path}?sig=1&ttl={int(expires.total_seconds())}"


def item(seq: int, event: str = "FACE_ABSENT", *, at: float = 0, **fields: Any) -> Incoming:
    source = {"FACE_ABSENT": "camera", "PHONE_DETECTED": "camera", "MULTIPLE_FACES": "camera"}
    return Incoming(
        seq=seq,
        event=event,
        source=fields.pop("source", source.get(event, "native")),
        started_at=T0 + timedelta(seconds=at),
        **fields,
    )


def eye_check(seq: int, *, at: float = 0, good: bool = True, **details: Any) -> Incoming:
    """The eye check before Start: five still looks at the corners and the middle of the screen,
    or (`good=False`) eyes that never held still."""

    def point(across: float, down: float) -> dict[str, float]:
        spread = 0.05 if good else 0.8
        numbers = {"yaw": across * 0.12, "pitch": 0.5 + down * 0.1, "eyeX": 0, "eyeY": 0}
        return {**numbers, "samples": 3, "spread": spread}

    corners = {
        "topLeft": point(1, -1),
        "topRight": point(-1, -1),
        "bottomRight": point(-1, 1),
        "bottomLeft": point(1, 1),
    }
    taken = (T0 + timedelta(seconds=at)).isoformat()
    return item(
        seq,
        "GAZE_CALIBRATED",
        at=at,
        source="camera",
        details={"corners": corners, "centre": point(0, 0), "taken_at": taken, **details},
    )


def look_away(
    seq: int, *, at: float, phase: str = "started", ms: int = 12_000, taken_back: bool = False
) -> Incoming:
    details: dict[str, Any] = {"phase": phase, "direction": "down"}
    if taken_back:
        details["unmeasured"] = True
    return item(
        seq,
        "GAZE_DEVIATION",
        at=at,
        source="camera",
        duration_ms=ms,
        confidence=0.9,
        details=details,
    )


class World:
    def __init__(self, org: UUID, interview: UUID, engine: ProctorEngine, clock: Clock) -> None:
        self.org, self.interview, self.engine, self.clock = org, interview, engine, clock
        self.session_id: UUID | None = None

    async def open(self) -> UUID:
        opened = await self.engine.open_session(self.org, self.interview, "1.4.0")
        self.session_id = opened.proctor_session_id
        return opened.proctor_session_id

    async def send(self, *items: Incoming) -> Any:
        assert self.session_id is not None
        return await self.engine.ingest(self.org, self.interview, self.session_id, list(items))

    async def beat(self, **status: Any) -> Any:
        assert self.session_id is not None
        body = {
            "camera": "on",
            "mic": "on",
            "screen": "capturing",
            "third_eye": "not_required",
            "displays": 1,
            "seq_high": 0,
            **status,
        }
        return await self.engine.heartbeat(self.org, self.interview, self.session_id, body)

    async def tick(self) -> None:
        assert self.session_id is not None
        await self.engine.tick(self.org, self.session_id)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def world(
    app_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
    clock: Clock,
) -> World:
    org = await make_organization("Acme")
    interview = await insert_interview(admin_engine, await make_hiring(org), status="in_progress")
    return World(org, interview, ProctorEngine(app_db, valkey, clock=clock), clock)


async def rows(db: Database, world: World, *where: Any) -> list[ProctorEvent]:
    async with db.tenant(world.org) as session:
        found = await session.scalars(
            select(ProctorEvent)
            .where(*where)
            # The server's own events have no `seq`; ids are in the order of writing.
            .order_by(ProctorEvent.started_at, ProctorEvent.seq, ProctorEvent.id)
        )
        return list(found.all())


async def set_interview(admin_engine: AsyncEngine, world: World, **columns: Any) -> None:
    sets = ", ".join(f"{name} = :{name}" for name in columns)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(f"UPDATE interviews SET {sets} WHERE id = :id"),  # noqa: S608 (test columns)
            {**columns, "id": world.interview},
        )


# The session and its policy.


async def test_a_session_opens_once_and_pins_the_policy(world: World, app_db: Database) -> None:
    first = await world.engine.open_session(world.org, world.interview, "1.4.0")
    again = await world.engine.open_session(world.org, world.interview, "1.4.1")
    assert again.proctor_session_id == first.proctor_session_id
    view = first.view()
    assert view["level"] == "standard" and view["checks"] == [
        "face",
        "focus",
        "gaze",
        "phone",
        "processes",
        "displays",
    ]
    assert view["thresholds"]["FACE_ABSENT"] == {"warn_after_ms": 5000, "critical_after_ms": 30000}
    assert view["heartbeat_seconds"] == 5 and view["batch_max_events"] == 100
    assert view["acked_through"] == 0 and view["single_display"] is False
    blocked = view["app_rules"]["blocked"]
    assert len(blocked) >= 30 and {"match", "value", "category"} <= set(blocked[0])
    assert all(rule["match"] != "name" or rule["with"] for rule in blocked)
    async with app_db.tenant(world.org) as session:
        row = await session.get_one(ProctorSession, first.proctor_session_id)
    assert row.policy_version == 1 and row.app_version == "1.4.1"


async def test_the_policy_follows_the_interviews_snapshot(
    world: World, admin_engine: AsyncEngine
) -> None:
    policy = {
        "proctoring_level": "strict",
        "third_eye": "required",
        "accommodations": ["relaxed_gaze", "assistive_technology"],
        "recording": {"screen": True, "camera": True},
    }
    await set_interview(admin_engine, world, policy=json.dumps(policy))
    view = (await world.engine.open_session(world.org, world.interview, "1.4.0")).view()
    assert view["level"] == "strict" and "audio" in view["checks"] and view["single_display"]
    assert view["thresholds"]["THIRD_EYE_DISCONNECTED"]["critical_after_ms"] == 60_000
    assert "GAZE_DEVIATION" not in view["thresholds"]
    assert view["accommodations"] == ["assistive_technology", "relaxed_gaze"]
    assert {"match": "path", "value": "C:\\Windows\\System32\\Narrator.exe"} in view["app_rules"][
        "allowed"
    ]


async def test_a_session_needs_a_running_interview(world: World, admin_engine: AsyncEngine) -> None:
    await set_interview(admin_engine, world, status="invited")
    with pytest.raises(Conflict) as early:
        await world.engine.open_session(world.org, world.interview, "1.4.0")
    assert early.value.code == "interview-not-open"
    await set_interview(admin_engine, world, status="completed")
    with pytest.raises(Conflict) as late:
        await world.engine.open_session(world.org, world.interview, "1.4.0")
    assert late.value.code == "proctor-session-closed"


# Events.


async def test_batches_are_idempotent_and_track_gaps(world: World, app_db: Database) -> None:
    await world.open()
    ack = await world.send(item(1), item(2, "WINDOW_MINIMIZED", at=1, duration_ms=4000))
    assert (ack.acked_through, ack.missing) == (2, [])
    gap = await world.send(item(5, "PHONE_DETECTED", at=2))
    assert (gap.acked_through, gap.missing) == (2, [3, 4])
    retry = await world.send(item(1), item(2, "WINDOW_MINIMIZED", at=1), item(5, "PHONE_DETECTED"))
    assert (retry.acked_through, retry.missing) == (2, [3, 4])
    stored = await rows(app_db, world)
    assert sorted(r.seq or 0 for r in stored if r.origin == "client") == [1, 2, 5]
    assert [r for r in stored if r.event == "TELEMETRY_GAP"] == []  # not until it has lasted
    filled = await world.send(item(4, at=3), item(3, at=3))
    assert (filled.acked_through, filled.missing) == (5, [])


async def test_a_batch_with_an_unknown_event_is_refused_whole(
    world: World, app_db: Database
) -> None:
    await world.open()
    with pytest.raises(Invalid) as refused:
        await world.send(item(1), item(2, "MAKE_COFFEE"))
    assert refused.value.code == "unknown-event"
    assert await rows(app_db, world) == []
    with pytest.raises(Invalid) as wild:
        await world.send(item(10**9))
    assert wild.value.code == "seq-out-of-range"


async def test_severity_comes_from_the_policy_and_keys_are_never_stored(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.send(
        item(1, "FACE_ABSENT", duration_ms=31_000, details={"keys": "secret", "frames": 12}),
        item(2, "APPLICATION_FOCUS_CHANGE", at=1, duration_ms=2000, details={"text": "typed"}),
        item(3, "PHONE_DETECTED", at=2, details={"severity_hint": "info"}),
    )
    face, focus, phone = await rows(app_db, world)
    assert (face.severity, focus.severity, phone.severity) == ("CRITICAL", "INFO", "CRITICAL")
    assert face.details["frames"] == 12 and "keys" not in face.details
    assert "text" not in focus.details
    assert phone.details["server"]["severity_hint"] == "INFO"
    assert face.policy_version == 1 and face.confidence is None


async def test_the_three_phases_of_an_episode_are_one_event_updated_in_place(
    world: World, app_db: Database, valkey: Redis
) -> None:
    await world.open()
    start = item(1, details={"phase": "started"}, duration_ms=0)
    mid = item(2, details={"phase": "escalated", "level": 1}, duration_ms=6000)
    end = item(3, details={"phase": "ended", "max_faces": 1}, duration_ms=31_000)
    await world.send(start)
    await world.send(mid)
    await world.send(end)
    await world.send(mid, start)  # a retry, out of order
    (episode,) = await rows(app_db, world)
    assert episode.phase == "ended" and episode.duration_ms == 31_000 and not episode.ongoing
    assert episode.severity == "CRITICAL" and episode.last_seq == 3 and episode.seq == 1
    assert episode.details["level"] == 1 and episode.details["max_faces"] == 1
    sent = await realtime.read(valkey, world.interview, "0")
    alerts = [e for e in sent if e.type == "PROCTOR_EVENT"]
    assert [a.data["change"] for a in alerts] == ["created", "updated", "updated"]
    assert {a.data["id"] for a in alerts} == {str(episode.id)}


async def test_a_repeated_warning_escalates(world: World, app_db: Database) -> None:
    await world.open()
    await world.send(
        *(item(n, "WINDOW_MINIMIZED", at=n * 10, duration_ms=4000) for n in range(1, 6))
    )
    severities = [r.severity for r in await rows(app_db, world)]
    assert severities == ["WARNING"] * 4 + ["CRITICAL"]


async def test_events_reach_the_realtime_stream_and_the_nudge_reaches_the_candidate(
    world: World, valkey: Redis
) -> None:
    await world.open()
    await world.send(item(1, "PHONE_DETECTED"))
    await world.send(item(2, "PHONE_DETECTED", at=1))  # inside the cooldown
    events = await realtime.read(valkey, world.interview, "0")
    alerts = [e for e in events if e.type == "PROCTOR_EVENT"]
    assert len(alerts) == 2 and alerts[0].data["severity"] == "CRITICAL"
    assert (
        alerts[0].data["event"] == "PHONE_DETECTED" and alerts[0].data["review_status"] == "pending"
    )
    notices = await nudges.read(valkey, world.interview, "0")
    assert len(notices) == 1 and notices[0][1]["kind"] == "phone_detected"
    hot = await valkey.hget(hot_key(world.interview), "notice")
    assert json.loads(hot)["kind"] == "phone_detected"


async def test_the_policy_can_turn_nudges_off(
    world: World, admin_engine: AsyncEngine, valkey: Redis
) -> None:
    policy = {"proctoring": {"nudges": {"enabled": False}}}
    await set_interview(admin_engine, world, policy=json.dumps(policy))
    await world.open()
    await world.send(item(1, "PHONE_DETECTED"))
    assert await nudges.read(valkey, world.interview, "0") == []


async def test_level_off_acknowledges_but_stores_nothing(
    world: World, admin_engine: AsyncEngine, app_db: Database
) -> None:
    await set_interview(admin_engine, world, policy=json.dumps({"proctoring_level": "off"}))
    await world.open()
    ack = await world.send(item(1, "PHONE_DETECTED"), item(2))
    assert ack.acked_through == 2
    assert await rows(app_db, world) == []


async def test_events_are_taken_for_a_while_after_the_interview_but_heartbeats_are_not(
    world: World, admin_engine: AsyncEngine
) -> None:
    await world.open()
    ended = T0 + timedelta(seconds=1)
    await set_interview(admin_engine, world, status="completed", ended_at=ended, completed_at=ended)
    world.clock.advance(120)
    assert (await world.send(item(1, "PHONE_DETECTED"))).acked_through == 1
    with pytest.raises(Conflict) as heartbeat:
        await world.beat()
    assert heartbeat.value.code == "proctor-session-closed"
    world.clock.advance(15 * 60)
    with pytest.raises(Conflict) as late:
        await world.send(item(2))
    assert late.value.code == "proctor-session-closed"


# Evidence.


async def test_snapshots_get_a_write_only_slot_and_are_linked_once(
    world: World, app_db: Database
) -> None:
    await world.open()
    storage = FakeUploads()
    digest = "a" * 64

    async def slot(**changes: Any) -> Any:
        assert world.session_id is not None
        body = {
            "kind": "screen",
            "seq": 1,
            "content_type": "image/jpeg",
            "size": 84_213,
            "sha256": digest,
            **changes,
        }
        return await world.engine.evidence_upload(
            world.org, world.interview, world.session_id, storage, **body
        )

    one = await slot()
    assert one.blob_path.endswith(f"/interviews/{world.interview}/evidence/1-screen.jpg")
    assert one.headers == {"x-ms-blob-type": "BlockBlob"} and "ttl=300" in one.upload_url
    assert (await slot()).blob_path == one.blob_path  # a retry
    with pytest.raises(Conflict) as other:
        await slot(sha256="b" * 64)
    assert other.value.code == "evidence-locked"
    for bad in ({"content_type": "text/html"}, {"kind": "disk"}, {"sha256": "xyz"}):
        with pytest.raises(Invalid):
            await slot(**bad)

    await world.send(
        item(
            1,
            "BLOCKED_PROCESS_DETECTED",
            evidence=[
                {"type": "snapshot", "blob_path": one.blob_path},
                {
                    "type": "snapshot",
                    "blob_path": f"{world.org}/interviews/{world.interview}/evidence/9-screen.jpg",
                },
            ],
            details={
                "name": "anydesk.exe",
                "publisher": "philandro Software GmbH",
                "category": "remote_access",
            },
        )
    )
    async with app_db.tenant(world.org) as session:
        (event,) = (await session.scalars(select(ProctorEvent))).all()
        evidence = (await session.scalars(select(ProctorEvidence))).all()
    assert event.details["server"]["rejected_evidence"][0].endswith("9-screen.jpg")
    linked = [e for e in evidence if e.origin == "client"]
    assert [e.proctor_event_id for e in linked] == [event.id] and linked[0].kind == "screenshot"
    assert "process_metadata" in {e.kind for e in evidence if e.origin == "server"}
    with pytest.raises(Conflict):
        await slot()  # claimed: it can't be given out again


# Heartbeats and what the server observes.


async def test_a_device_the_server_sees_down_becomes_an_event_that_grows_and_closes(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.beat()
    world.clock.advance(5)
    await world.beat(camera="off")
    await world.tick()
    assert await rows(app_db, world) == []  # inside the debounce
    world.clock.advance(5)
    await world.beat(camera="off")
    await world.tick()
    (down,) = await rows(app_db, world)
    assert down.event == "CAMERA_DISCONNECTED" and down.origin == "server" and down.ongoing
    assert down.severity == "WARNING" and down.seq is None
    world.clock.advance(6)
    await world.beat(camera="off")
    await world.tick()
    (down,) = await rows(app_db, world)
    assert down.severity == "CRITICAL"
    world.clock.advance(2)
    await world.beat(camera="on")
    await world.tick()
    down, back = await rows(app_db, world)
    assert not down.ongoing and 12_000 <= (down.duration_ms or 0) <= 14_000
    assert back.event == "CAMERA_RECONNECTED" and back.severity == "INFO"


async def test_the_devices_own_report_of_a_disconnection_joins_the_servers_sighting(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.beat(mic="off")
    world.clock.advance(6)
    await world.beat(mic="off")
    await world.tick()
    world.clock.advance(1)
    await world.send(item(1, "MIC_DISCONNECTED", at=5, duration_ms=3000, source="audio"))
    (event,) = await rows(app_db, world)
    assert event.origin == "server" and event.details["client_reported"] is True


async def live(world: World, app_db: Database, seconds: int, **status: Any) -> None:
    """`seconds` of an interview: a heartbeat every 5 s, and the watcher only when it is due."""
    for second in range(seconds):
        if second % 5 == 0:
            await world.beat(**status)
        async with app_db.tenant(world.org) as session:
            due = (await session.get_one(ProctorSession, world.session_id)).watch_at
        if due is not None and due <= world.clock():
            await world.tick()
        world.clock.advance(1)


async def test_a_disconnection_grows_and_closes_while_heartbeats_keep_coming(
    world: World, app_db: Database
) -> None:
    """B5: each heartbeat used to put the watcher off, so the event stayed open to the end."""
    await world.open()
    await live(world, app_db, 10)
    await live(world, app_db, 20, camera="off")
    [down] = await rows(app_db, world)
    assert down.event == "CAMERA_DISCONNECTED" and down.ongoing
    assert (down.duration_ms or 0) >= 10_000
    await live(world, app_db, 10)
    down, back = await rows(app_db, world)
    assert not down.ongoing and down.duration_ms == 20_000
    assert back.event == "CAMERA_RECONNECTED"


async def test_a_recovered_disconnection_ends_when_it_recovered_not_with_the_interview(
    world: World, app_db: Database, admin_engine: AsyncEngine
) -> None:
    await world.open()
    await live(world, app_db, 10, mic="off")
    await world.beat()
    await set_interview(admin_engine, world, status="completed")
    world.clock.advance(60)
    await world.tick()
    [down] = await rows(app_db, world)
    assert down.event == "MIC_DISCONNECTED" and down.duration_ms == 10_000


async def test_a_flap_inside_the_debounce_raises_nothing(world: World, app_db: Database) -> None:
    await world.open()
    await world.beat(screen="stopped")
    world.clock.advance(2)
    await world.beat(screen="capturing")
    world.clock.advance(5)
    await world.tick()
    assert await rows(app_db, world) == []


async def test_missed_heartbeats_raise_a_telemetry_gap_that_closes_when_they_resume(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.beat()
    world.clock.advance(10)
    await world.tick()
    assert await rows(app_db, world) == []
    world.clock.advance(15)
    await world.tick()
    (gap,) = await rows(app_db, world)
    assert gap.event == "TELEMETRY_GAP" and gap.ongoing and gap.severity == "WARNING"
    assert gap.started_at == T0  # from the last heartbeat
    world.clock.advance(20)
    await world.beat()
    await world.tick()
    (gap,) = await rows(app_db, world)
    assert not gap.ongoing and 44_000 <= (gap.duration_ms or 0) <= 46_000


async def test_a_session_that_never_sends_a_heartbeat_is_a_gap_from_its_opening(
    world: World, app_db: Database
) -> None:
    await world.open()
    world.clock.advance(30)
    await world.tick()
    (gap,) = await rows(app_db, world)
    assert gap.event == "TELEMETRY_GAP" and gap.started_at == T0


async def test_a_session_left_open_for_months_is_still_watched(
    world: World, app_db: Database
) -> None:
    """The gap's length once outgrew its column after 24 days, so watching it failed every
    second from then on. A length says "very long" from six hours up, as the device's does."""
    await world.open()
    world.clock.advance(70 * 24 * 3600)
    await world.tick()
    (gap,) = await rows(app_db, world)
    assert gap.event == "TELEMETRY_GAP" and gap.duration_ms == MAX_DURATION_MS
    world.clock.advance(10)
    await world.tick()
    (gap,) = await rows(app_db, world)
    assert gap.duration_ms == MAX_DURATION_MS


async def test_an_interruption_pauses_the_watch_and_a_return_resumes_it(
    world: World, app_db: Database, admin_engine: AsyncEngine
) -> None:
    await world.open()
    await world.beat()
    await set_interview(admin_engine, world, status="interrupted")
    world.clock.advance(60)
    await world.tick()
    world.clock.advance(60)
    await world.tick()
    assert [r.event for r in await rows(app_db, world)] == ["SESSION_INTERRUPTED"]
    await set_interview(admin_engine, world, status="in_progress")
    world.clock.advance(5)
    await world.tick()
    world.clock.advance(5)
    await world.tick()
    events = [r.event for r in await rows(app_db, world)]
    assert events == ["SESSION_INTERRUPTED", "SESSION_RESUMED"]


async def test_the_watcher_closes_the_session_with_the_interview(
    world: World, app_db: Database, admin_engine: AsyncEngine
) -> None:
    await world.open()
    await world.beat()
    await set_interview(admin_engine, world, status="completed")
    world.clock.advance(60)
    await world.tick()
    async with app_db.tenant(world.org) as session:
        row = await session.get_one(ProctorSession, world.session_id)
    assert row.status == "closed" and row.closed_at is not None and row.watch_at is None
    assert await rows(app_db, world) == []  # no gap for the silence after the end


async def test_a_recording_gap_is_an_event_of_its_own_length(
    world: World, app_db: Database
) -> None:
    await world.open()
    start = T0 + timedelta(seconds=30)
    assert await world.engine.record_gap(world.org, world.interview, "screen-1", start, 45_000)
    assert await world.engine.record_gap(world.org, world.interview, "camera", start, 2_000)
    gap, loss = await rows(app_db, world)
    assert gap.event == "SCREEN_CAPTURE_STOPPED" and gap.severity == "CRITICAL"
    assert (
        gap.duration_ms == 45_000 and not gap.ongoing and gap.details["reason"] == "recording_gap"
    )
    assert loss.event == "TELEMETRY_GAP" and loss.severity == "WARNING"
    assert loss.details["recording_gap"]["track"] == "camera"
    # The same screen gap reported again changes nothing but its note.
    await world.engine.record_gap(world.org, world.interview, "screen-1", start, 45_000)
    assert len(await rows(app_db, world)) == 2


async def test_recording_gap_events_of_the_upload_service_are_read(
    world: World, app_db: Database
) -> None:
    from hirevion_core.proctoring.watcher import handle_gap

    await world.open()
    await world.beat()
    start = world.clock.now

    def payload(**fields: Any) -> dict[str, Any]:
        return {
            "interview_id": str(world.interview),
            "track": "screen-1",
            "kind": "stalled",
            "state": "open",
            "from_seq": 4,
            "to_seq": None,
            "from_time": start.isoformat(),
            "to_time": None,
            **fields,
        }

    # A stall that lasts is an event that grows; one that ends is closed.
    await handle_gap(world.engine, world.org, payload())
    world.clock.advance(40)
    await world.beat()
    await world.tick()
    (stall,) = await rows(app_db, world)
    assert (
        stall.event == "SCREEN_CAPTURE_STOPPED" and stall.ongoing and stall.severity == "CRITICAL"
    )
    assert stall.details["sources"] == ["upload:screen-1"]
    end = world.clock.now
    await handle_gap(
        world.engine, world.org, payload(state="closed", to_seq=6, to_time=end.isoformat())
    )
    world.clock.advance(1)
    await world.beat()
    await world.tick()
    (stall,) = await rows(app_db, world)
    assert not stall.ongoing and 39_000 <= (stall.duration_ms or 0) <= 42_000
    # A hole found at assembly is a finished event of the hole's length.
    hole = payload(
        track="mic",
        kind="missing",
        state="closed",
        from_seq=9,
        to_seq=12,
        from_time=(start + timedelta(seconds=100)).isoformat(),
        to_time=(start + timedelta(seconds=140)).isoformat(),
    )
    await handle_gap(world.engine, world.org, hole)
    events = await rows(app_db, world)
    gap = next(r for r in events if r.event == "TELEMETRY_GAP" and r.details.get("reason"))
    assert gap.duration_ms == 40_000 and gap.details["recording_gap"]["kind"] == "missing"
    # A time nothing was recorded, though no number is missing (the app was closed).
    away = payload(
        kind="not_recorded",
        state="closed",
        from_seq=None,
        to_seq=None,
        from_time=(start + timedelta(seconds=300)).isoformat(),
        to_time=(start + timedelta(seconds=325)).isoformat(),
    )
    await handle_gap(world.engine, world.org, away)
    holes = [r.details.get("recording_gap") or {} for r in await rows(app_db, world)]
    assert [h["duration_ms"] for h in holes if h.get("kind") == "not_recorded"] == [25_000]
    events = await rows(app_db, world)
    # Kinds this engine doesn't know are left alone.
    await handle_gap(world.engine, world.org, payload(kind="skipped"))
    assert len(await rows(app_db, world)) == len(events)


async def test_livekit_sightings_are_votes_the_watcher_acts_on(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.beat()
    down_at = world.clock.now
    await world.engine.observe(world.org, world.interview, "screen", "livekit", "down", down_at)
    world.clock.advance(6)
    # The desktop still says it is capturing; LiveKit's view stands.
    await world.beat(screen="capturing")
    await world.tick()
    (event,) = await rows(app_db, world)
    assert event.event == "SCREEN_CAPTURE_STOPPED" and event.details["sources"] == ["livekit"]
    await world.engine.observe(
        world.org, world.interview, "screen", "livekit", "up", world.clock.now
    )
    world.clock.advance(1)
    await world.tick()
    (event,) = await rows(app_db, world)
    assert not event.ongoing


def screen_stall(world: World, start: datetime, **fields: Any) -> dict[str, Any]:
    return {
        "interview_id": str(world.interview),
        "track": "screen-1",
        "kind": "stalled",
        "state": "open",
        "from_seq": 4,
        "to_seq": None,
        "from_time": start.isoformat(),
        "to_time": None,
        **fields,
    }


async def test_a_screen_livekit_still_has_is_not_stopped_when_its_recording_comes_late(
    world: World, app_db: Database
) -> None:
    """A slow line holds the recording's pieces back while the picture goes on. That is missing
    data, not a candidate who stopped sharing: no critical event, and nothing to tell them."""
    from hirevion_core.proctoring.watcher import handle_gap

    await world.open()
    await world.beat()
    start = world.clock.now
    live = ("screen", "livekit")
    await world.engine.observe(world.org, world.interview, *live, "up", start)
    await handle_gap(world.engine, world.org, screen_stall(world, start))
    world.clock.advance(98)
    await world.beat()
    await world.tick()
    (late,) = await rows(app_db, world)
    assert (late.event, late.severity, late.ongoing) == ("TELEMETRY_GAP", "WARNING", True)
    assert late.details["sources"] == ["upload:screen-1"]

    # The pieces arrive: over, whatever LiveKit says by then.
    came = world.clock.now
    await handle_gap(
        world.engine,
        world.org,
        screen_stall(world, start, state="closed", to_seq=3, to_time=came.isoformat()),
    )
    world.clock.advance(1)
    await world.beat()
    await world.tick()
    (late,) = await rows(app_db, world)
    assert not late.ongoing

    # LiveKit losing the picture is a stopped screen, as before.
    await world.engine.observe(world.org, world.interview, *live, "down", world.clock.now)
    world.clock.advance(6)
    await world.beat()
    await world.tick()
    assert [r.event for r in await rows(app_db, world)] == [
        "TELEMETRY_GAP",
        "SCREEN_CAPTURE_STOPPED",
    ]


async def test_what_was_never_recorded_is_a_stopped_screen_whatever_livekit_showed(
    world: World, app_db: Database
) -> None:
    from hirevion_core.proctoring.watcher import handle_gap

    await world.open()
    await world.beat()
    start = world.clock.now
    await world.engine.observe(world.org, world.interview, "screen", "livekit", "up", start)
    await handle_gap(world.engine, world.org, screen_stall(world, start))
    world.clock.advance(40)
    await world.beat()
    await world.tick()
    until = (start + timedelta(seconds=40)).isoformat()
    hole = screen_stall(world, start, kind="missing", state="closed", to_seq=7, to_time=until)
    await handle_gap(world.engine, world.org, hole)
    found = {r.event: r for r in await rows(app_db, world)}
    assert found["SCREEN_CAPTURE_STOPPED"].severity == "CRITICAL"
    assert found["SCREEN_CAPTURE_STOPPED"].duration_ms == 40_000


async def test_livekits_view_from_the_moment_of_coming_back_counts(
    world: World, app_db: Database, admin_engine: AsyncEngine
) -> None:
    """The candidate's app shares the screen again before the interview is running again, and the
    uploads are at their slowest just then."""
    from hirevion_core.proctoring.watcher import handle_gap

    await world.open()
    await world.beat()
    await set_interview(admin_engine, world, status="interrupted")
    await world.tick()
    for channel, state in (("screen", "up"), ("camera", "down")):
        world.clock.advance(1)
        await world.engine.observe(
            world.org, world.interview, channel, "livekit", state, world.clock.now
        )
    await set_interview(admin_engine, world, status="in_progress")
    world.clock.advance(1)
    await world.tick()
    await handle_gap(world.engine, world.org, screen_stall(world, world.clock.now))
    world.clock.advance(40)
    await world.beat()
    await world.tick()
    # The camera's "down" was the leaving itself: it isn't held against them afterwards.
    assert [r.event for r in await rows(app_db, world)] == [
        "SESSION_INTERRUPTED",
        "SESSION_RESUMED",
        "TELEMETRY_GAP",
    ]


# C7-1: what the third eye's vision agent sees.


async def evidence_of(db: Database, world: World, event_id: UUID) -> list[ProctorEvidence]:
    async with db.tenant(world.org) as session:
        found = await session.scalars(
            select(ProctorEvidence)
            .where(ProctorEvidence.proctor_event_id == event_id)
            .order_by(ProctorEvidence.kind)
        )
        return list(found.all())


def snapshot(name: str) -> Snapshot:
    return Snapshot(f"org/interviews/x/evidence/{name}.jpg", 48_213, "a" * 64)


async def test_a_phone_the_vision_agent_sees_is_a_third_eye_event_with_its_snapshot(
    world: World, app_db: Database, valkey: Redis
) -> None:
    await world.open()
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="PHONE_DETECTED",
        started_at=T0 + timedelta(seconds=10),
        duration_ms=2_000,
        details={"phones": 1, "score": 0.71},
        snapshot=snapshot("phone"),
    )
    assert event_id is not None
    (event,) = await rows(app_db, world)
    assert (event.origin, event.source, event.severity) == ("server", "third_eye", "CRITICAL")
    assert event.ongoing and event.duration_ms == 2_000
    assert event.details["third_eye"] == {"phones": 1, "score": 0.71}
    kinds = {e.kind: e for e in await evidence_of(app_db, world, event_id)}
    shot = kinds["screenshot"]
    assert (shot.origin, shot.blob_path, shot.content_type) == (
        "server",
        "org/interviews/x/evidence/phone.jpg",
        "image/jpeg",
    )
    assert (shot.bytes, shot.sha256) == (48_213, "a" * 64)
    assert "third_eye_segment" in kinds  # the phone's recording around it
    # The candidate is told, and the recruiter sees it live.
    notices = await nudges.read(valkey, world.interview, "0")
    assert [n[1]["kind"] for n in notices] == ["phone_detected"]
    alerts = [
        e for e in await realtime.read(valkey, world.interview, "0") if e.type == "PROCTOR_EVENT"
    ]
    assert alerts[-1].data["event"] == "PHONE_DETECTED"


async def test_a_possible_phone_warns_nobody_until_the_vision_agent_is_sure(
    world: World, app_db: Database, valkey: Redis
) -> None:
    """C9, ADR-0112: kept with its picture for a person to look at; no nudge, no reminder."""
    await world.open()
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="PHONE_DETECTED",
        started_at=T0 + timedelta(seconds=10),
        duration_ms=2_000,
        details={"phones": 1, "best_phone": 0.44, "sure": False},
        snapshot=snapshot("possible"),
    )
    assert event_id is not None
    await world.engine.detection_progress(world.org, world.interview, event_id, duration_ms=60_000)
    (event,) = await rows(app_db, world)
    assert event.severity == "INFO" and event.ongoing
    assert event.details["server"]["reasons"][-1] == "capped:possible-phone"
    assert [e.kind for e in await evidence_of(app_db, world, event_id)] == ["screenshot"]
    assert await nudges.read(valkey, world.interview, "0") == []

    await world.engine.detection_progress(
        world.org, world.interview, event_id, duration_ms=64_000, sure=True
    )
    (event,) = await rows(app_db, world)
    assert event.severity == "CRITICAL" and event.duration_ms == 64_000 and event.ongoing
    assert event.details["third_eye"] == {"phones": 1, "best_phone": 0.44, "sure": True}
    assert "third_eye_segment" in {e.kind for e in await evidence_of(app_db, world, event_id)}
    notices = await nudges.read(valkey, world.interview, "0")
    assert [n[1]["kind"] for n in notices] == ["phone_detected"]

    await world.engine.detection_ended(world.org, world.interview, event_id, duration_ms=70_000)
    (event,) = await rows(app_db, world)
    assert event.severity == "CRITICAL" and not event.ongoing


async def test_the_computers_camera_asks_for_a_picture_of_a_possible_phone(
    world: World, app_db: Database, valkey: Redis
) -> None:
    await world.open()
    possible = {"phase": "started", "best_phone": 0.55, "sure": False}
    await world.send(item(1, "PHONE_DETECTED", at=5, duration_ms=2_100, details=possible))
    (event,) = await rows(app_db, world)
    assert event.severity == "INFO"
    (asked,) = await evidence_of(app_db, world, event.id)
    assert asked.ref["capture"] == "camera" and asked.ref["status"] == "requested"
    assert await nudges.read(valkey, world.interview, "0") == []
    sure = {"phase": "escalated", "best_phone": 0.8, "sure": True}
    await world.send(item(2, "PHONE_DETECTED", at=5, duration_ms=3_200, details=sure))
    (event,) = await rows(app_db, world)
    assert event.severity == "CRITICAL" and event.details["sure"] is True
    notices = await nudges.read(valkey, world.interview, "0")
    assert [n[1]["kind"] for n in notices] == ["phone_detected"]


async def test_a_second_person_episode_warns_and_closes_with_its_length(
    world: World, app_db: Database, valkey: Redis
) -> None:
    await world.open()
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="UNEXPECTED_PERSON_DETECTED",
        started_at=T0 + timedelta(seconds=20),
        duration_ms=3_000,
        details={"people": 2},
        snapshot=snapshot("person"),
    )
    assert event_id is not None
    notices = await nudges.read(valkey, world.interview, "0")
    assert [n[1]["kind"] for n in notices] == ["multiple_faces"]
    await world.engine.detection_ended(world.org, world.interview, event_id, duration_ms=9_000)
    (event,) = await rows(app_db, world)
    assert event.severity == "CRITICAL" and not event.ongoing and event.duration_ms == 9_000


async def test_nothing_is_recorded_when_proctoring_is_off(
    world: World, admin_engine: AsyncEngine, app_db: Database
) -> None:
    await set_interview(admin_engine, world, policy=json.dumps({"proctoring_level": "off"}))
    await world.open()
    found = await world.engine.detected(
        world.org,
        world.interview,
        event="PHONE_DETECTED",
        started_at=T0,
        duration_ms=2_000,
        details={},
        snapshot=snapshot("off"),
    )
    assert found is None and await rows(app_db, world) == []


# The running processes when the interview starts (owner, 2026-11-21: "background process list
# should be saved"; ADR-0046).


async def test_the_process_list_at_the_start_is_saved_whole_as_evidence(
    world: World, app_db: Database
) -> None:
    await world.open()
    processes = [
        {
            "name": f"app{n}.exe",
            "path": rf"C:\Program Files\App{n}\app{n}.exe",
            "publisher": "Example Ltd",
            "window_titles": [f"Window {n}"] if n % 10 == 0 else [],
            "keystrokes": "never stored",
        }
        for n in range(150)
    ]
    await world.send(item(1, "PROCESS_INVENTORY", details={"count": 150, "processes": processes}))
    async with app_db.tenant(world.org) as session:
        (event,) = (await session.scalars(select(ProctorEvent))).all()
        (kept,) = (await session.scalars(select(ProctorEvidence))).all()
    assert event.severity == "INFO" and event.details["count"] == 150
    # The list leaves the event's details (bounded at 40 items) for its evidence, whole.
    assert "processes" not in event.details
    assert event.details["windows"] == [f"app{n}.exe" for n in range(0, 150, 10)]
    assert kept.kind == "process_metadata" and kept.proctor_event_id == event.id
    assert kept.origin == "client" and len(kept.ref["processes"]) == 150
    assert kept.ref["processes"][10] == {
        "name": "app10.exe",
        "path": r"C:\Program Files\App10\app10.exe",
        "publisher": "Example Ltd",
        "window_titles": ["Window 10"],
    }


async def test_apps_opened_and_closed_are_kept_as_records(world: World, app_db: Database) -> None:
    """C8-27 (owner, 2026-12-06): each app with a window that opens or closes during the
    interview, for the recruiter's list of background apps. A record, never a finding."""
    await world.open()
    opened = {
        "pid": 40,
        "name": "notepad.exe",
        "publisher": None,
        "start_time": "2026-12-06T10:00:01.000Z",
        "already_running": False,
    }
    await world.send(
        item(1, "APPLICATION_OPENED", at=5, details=opened),
        item(2, "APPLICATION_CLOSED", at=65, details={"pid": 40, "name": "notepad.exe"}),
    )
    async with app_db.tenant(world.org) as session:
        found = (await session.scalars(select(ProctorEvent).order_by(ProctorEvent.seq))).all()
    assert [(e.event, e.severity) for e in found] == [
        ("APPLICATION_OPENED", "INFO"),
        ("APPLICATION_CLOSED", "INFO"),
    ]
    assert found[0].details["name"] == "notepad.exe" and found[0].details["pid"] == 40


async def test_once_the_session_is_pinned_the_briefing_shows_its_app_rules(
    world: World, app_db: Database, admin_engine: AsyncEngine
) -> None:
    # What the desktop asks to close must be what the interview reports (ADR-0046 review).
    from hirevion_core.interview_session.briefing import briefing
    from hirevion_core.models import Interview

    session_id = await world.open()
    rule = {"match": "name", "value": "pinned-app", "category": "ai_assistant"}
    pinned = {"blocked": [rule], "allowed": []}
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE proctor_sessions SET policy = jsonb_set(policy, '{app_rules}', "
                "CAST(:rules AS jsonb)) WHERE id = :id"
            ),
            {"rules": json.dumps(pinned), "id": session_id},
        )
    async with app_db.tenant(world.org) as session:
        interview = await session.get_one(Interview, world.interview)
        assert (await briefing(session, interview)).app_rules == pinned


# C7-2 (2026-11-26): the two cameras correlated, and a second voice in the candidate's audio.


async def test_a_second_person_both_cameras_saw_carries_the_other_cameras_event(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.send(item(1, "MULTIPLE_FACES", at=10, duration_ms=4_000))
    (camera,) = await rows(app_db, world)
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="UNEXPECTED_PERSON_DETECTED",
        started_at=T0 + timedelta(seconds=14),
        duration_ms=3_000,
        details={"people": 2},
        snapshot=snapshot("both"),
    )
    found = {row.id: row for row in await rows(app_db, world)}
    server = found[event_id].details["server"]
    assert server["corroborated_by"] == [str(camera.id)]
    assert "both-cameras" in server["reasons"]


async def test_a_new_third_eye_signal_is_recorded_with_its_measures(
    world: World, app_db: Database
) -> None:
    await world.open()
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="THIRD_EYE_VIEW_CHANGED",
        started_at=T0 + timedelta(seconds=30),
        duration_ms=5_000,
        details={"people": 1, "phones": 0, "view_match": 0.21},
        snapshot=snapshot("moved"),
    )
    (event,) = await rows(app_db, world)
    assert event.id == event_id
    assert (event.source, event.severity) == ("third_eye", "WARNING")
    assert event.details["third_eye"]["view_match"] == 0.21


async def test_another_voice_is_an_audio_event_without_a_picture(
    world: World, app_db: Database
) -> None:
    await world.open()
    event_id = await world.engine.detected(
        world.org,
        world.interview,
        event="ADDITIONAL_SPEAKER_DETECTED",
        started_at=T0 + timedelta(seconds=40),
        duration_ms=0,
        details={"speakers": 2, "words": 6},
        snapshot=None,
        source="audio",
        ongoing=False,
    )
    (event,) = await rows(app_db, world)
    assert event.id == event_id
    assert (event.origin, event.source, event.ongoing) == ("server", "audio", False)
    assert event.details["audio"] == {"speakers": 2, "words": 6}
    assert event.details["reason"] == "speaker_diarization"
    assert await evidence_of(app_db, world, event_id) == []


async def test_a_look_away_counts_against_a_good_eye_check(world: World, app_db: Database) -> None:
    await world.open()
    ack = await world.send(
        eye_check(1), look_away(2, at=60), look_away(3, at=60, phase="ended", ms=15_000)
    )
    assert ack.acked_through == 3
    [row] = await rows(app_db, world, ProctorEvent.event == "GAZE_DEVIATION")
    assert row.severity == "WARNING" and row.duration_ms == 15_000
    assert row.details["server"]["gaze_quality"] == pytest.approx(0.917)


@pytest.mark.parametrize(
    ("before", "reason"),
    [
        ([], "no_check"),
        (
            [item(1, "GAZE_CALIBRATION_FAILED", source="camera", details={"reason": "skipped"})],
            "failed",
        ),
        ([eye_check(1, good=False)], "weak"),
        ([eye_check(1, taken_at=(T0 - timedelta(days=1)).isoformat())], "stale"),
        ([eye_check(1), item(2, "EXTERNAL_DISPLAY_CHANGE", at=30)], "changed"),
    ],
    ids=["none", "failed", "weak", "stale", "display changed"],
)
async def test_a_look_away_without_a_good_eye_check_leaves_no_trace_against_the_candidate(
    world: World, app_db: Database, before: list[Incoming], reason: str
) -> None:
    # C9, ADR-0112: whatever the device claims, the server takes the report and keeps nothing:
    # no event, no picture, no reminder, and nothing for another event to lean on.
    session_id = await world.open()
    seq = len(before) + 1
    ack = await world.send(
        *before, look_away(seq, at=60), look_away(seq + 1, at=60, phase="ended", ms=40_000)
    )
    assert ack.acked_through == seq + 1 and ack.missing == []
    assert await rows(app_db, world, ProctorEvent.event == "GAZE_DEVIATION") == []
    async with app_db.tenant(world.org) as session:
        proctor = await session.get_one(ProctorSession, session_id)
        assert proctor.observed["gaze"] == {"dropped": 1, "reason": reason}
        asked = await session.scalars(select(ProctorEvidence.ref))
        # (A display that was connected asks for its own picture.)
        assert all(ref["capture"] != "camera" for ref in asked if "capture" in ref)
    # Sending the batch again is still a duplicate, not a second report.
    await world.send(look_away(seq, at=60))
    async with app_db.tenant(world.org) as session:
        proctor = await session.get_one(ProctorSession, session_id)
        assert proctor.observed["gaze"]["dropped"] == 1


async def test_a_look_away_the_desktop_takes_back_stops_counting(
    world: World, app_db: Database
) -> None:
    # The candidate had moved their chair: they never came back to where the eye check says their
    # screen is. The event stays in the log, as information nobody is shown as a look away.
    session_id = await world.open()
    world.clock.advance(800)  # events ahead of the server's clock would all count as now
    await world.send(eye_check(1), look_away(2, at=60), look_away(3, at=400))
    await world.send(look_away(4, at=60, phase="ended", ms=30_000, taken_back=True))
    async with app_db.tenant(world.org) as session:
        events = select(ProctorEvent).where(ProctorEvent.event == "GAZE_DEVIATION")
        [moved, looked] = (await session.scalars(events.order_by(ProctorEvent.started_at))).all()
        assert (moved.severity, looked.severity) == ("INFO", "WARNING")
        counted = (await session.scalars(events.where(gaze.counts()))).all()
        assert [row.id for row in counted] == [looked.id]
        proctor = await session.get_one(ProctorSession, session_id)
        assert proctor.observed["gaze"] == {"dropped": 1, "reason": "moved"}
    # An earlier phase that arrives late doesn't bring it back.
    await world.send(look_away(5, at=60, phase="escalated", ms=20_000))
    [late, _] = await rows(app_db, world, ProctorEvent.event == "GAZE_DEVIATION")
    assert late.severity == "INFO" and late.details["server"]["gaze_quality"] is None
    # One that was never reported before is only counted as dropped.
    await world.send(look_away(6, at=700, phase="ended", ms=30_000, taken_back=True))
    assert len(await rows(app_db, world, ProctorEvent.event == "GAZE_DEVIATION")) == 2


async def test_a_failed_eye_check_is_information_and_asks_for_nothing(
    world: World, app_db: Database
) -> None:
    await world.open()
    await world.send(
        item(1, "GAZE_CALIBRATION_FAILED", source="camera", details={"reason": "unclear"})
    )
    [row] = await rows(app_db, world, ProctorEvent.event == "GAZE_CALIBRATION_FAILED")
    assert row.severity == "INFO"
    async with app_db.tenant(world.org) as session:
        assert (await session.scalars(select(ProctorEvidence))).all() == []


# C9 (ADR-0115): what the app says, against what arrives.


async def segment(admin_engine: AsyncEngine, world: World, track: str, seq: int, sha: str) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO recording_segments (id, organization_id, interview_id, track, seq, "
                "started_at, duration_ms, bytes, sha256, container, codec, blob_path, state) "
                "VALUES (:id, :org, :iv, :track, :seq, :at, 10000, 10, :sha, 'webm', 'vp8', "
                ":path, 'acknowledged')"
            ),
            {
                "id": uuid7(),
                "org": world.org,
                "iv": world.interview,
                "track": track,
                "seq": seq,
                "at": T0,
                "sha": sha * 64,
                "path": f"{track}/{seq}",
            },
        )


async def test_an_app_whose_story_doesnt_fit_is_noticed_once_for_each_thing(
    world: World, app_db: Database, admin_engine: AsyncEngine, clock: Clock
) -> None:
    """It says all is well: every device on, nothing to report. What arrives says otherwise."""
    await world.open()
    await world.send(item(1, "WINDOW_MINIMIZED"), item(2, "WINDOW_MINIMIZED", at=9))
    for seq, sha in enumerate("aba"):  # the camera's first ten seconds again
        await segment(admin_engine, world, "camera", seq, sha)
    await segment(admin_engine, world, "screen-1", 0, "c")

    async def beats(count: int, **says: Any) -> None:
        for _ in range(count):
            clock.now += timedelta(seconds=10)
            await world.beat(**says)

    async def found() -> list[Any]:
        kept = await rows(app_db, world, ProctorEvent.origin == "server")
        return [(e.event, e.severity, e.details["reason"]) for e in kept if "reason" in e.details]

    await beats(6, seq_high=2, displays=2)
    assert await found() == [("TELEMETRY_GAP", "WARNING", "recording_repeats")]
    await beats(18, seq_high=0, displays=2)
    assert sorted(reason for _, _, reason in await found()) == [
        "display_not_recorded",
        "events_withheld",
        "no_process_list",
        "recording_repeats",
    ]
    await beats(12, seq_high=0, displays=2)
    assert len(await found()) == 4


async def test_an_honest_app_raises_nothing_in_a_whole_interview(
    world: World, app_db: Database, admin_engine: AsyncEngine, clock: Clock
) -> None:
    await world.open()
    await world.send(item(1, "PROCESS_INVENTORY", details={"count": 1, "processes": []}))
    for seq, sha in enumerate("abcdef"):
        await segment(admin_engine, world, "camera", seq, sha)
    await segment(admin_engine, world, "screen-1", 0, "c")
    for number in range(40):
        clock.now += timedelta(seconds=10)
        await world.beat(seq_high=1 + number // 10)
    kept = await rows(app_db, world, ProctorEvent.origin == "server")
    assert [e.event for e in kept] == []
