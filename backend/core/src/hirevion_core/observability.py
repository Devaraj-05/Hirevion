"""The PRD §96 signals as OpenTelemetry metrics (SP-23 D7-4, ADR-0069).

Events are counted where they happen (`signals()`): AI calls, the voice pipeline's stages,
LiveKit's room events, recording gaps, failed uploads, interviews started and ended, the desktop
resuming after a crash, and the proctoring engine's events and errors. The stores and queues are
sampled every 30 seconds by `HealthSampler`, in the workers: whether the database, Valkey and
blob storage answer and how fast, Valkey's memory, the outbox's backlog, each event stream's
length and unacknowledged entries, and the dead letters. It also says how old the last good
backup and the last good test restore are (ADR-0139).

Everything goes out through the process's OTel meter provider (`telemetry.setup_telemetry`), to
Grafana's otel-lgtm locally, where `infrastructure/local/grafana` provisions the §96 dashboard
and its alerts. With telemetry off, the instruments are no-ops. Attributes are fixed sets
(purpose, provider, stage, kind): never a tenant, a person or free text.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache, partial, wraps
from typing import TYPE_CHECKING

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Meter, Observation
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from hirevion_core.engine.pace import BUDGETS
from hirevion_core.outbox import STREAM_PREFIX

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncSession

    from hirevion_core.db.session import Database
    from hirevion_core.storage.service import StorageService

log = logging.getLogger(__name__)

METER_NAME = "hirevion"
SAMPLE_SECONDS = 30.0
PROBE_TIMEOUT_SECONDS = 2.0
# The steps of a spoken reply; `engine/pace.py` has their budgets (ADR-0113).
VOICE_STAGES = frozenset({"eou", "llm_ttft", *BUDGETS})
_REASON_MAX = 40
# Bucket edges where the alerts look: PRD §100 (AI 2-4 s), the 2.5 s first spoken word.
AI_BUCKETS_MS = (
    100,
    250,
    500,
    1000,
    2000,
    3000,
    4000,
    5000,
    7500,
    10_000,
    15_000,
    20_000,
    30_000,
    45_000,
    60_000,
    120_000,
)
VOICE_BUCKETS_S = (0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0, 5.0, 10.0)
ENDED_FROM = frozenset({"in_progress", "interrupted"})
_PENDING = "hv_signals_after_commit"
DEAD_PREFIX = "hv:dead:"


def _never_raises[**P](method: Callable[P, None]) -> Callable[P, None]:
    """A metric must never fail the work it measures (an AI call already paid for, a commit)."""

    @wraps(method)
    def safe(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            method(*args, **kwargs)
        except Exception:  # an SDK or exporter fault: logged, never raised
            log.exception("Recording a metric failed")

    return safe


class Signals:
    """The counters and histograms recorded where things happen. Every method swallows (and
    logs) its own failure."""

    def __init__(self, meter: Meter) -> None:
        self._ai = meter.create_histogram(
            "hv.ai.latency",
            unit="ms",
            description="AI call latency, by purpose and outcome",
            explicit_bucket_boundaries_advisory=AI_BUCKETS_MS,
        )
        self._unpriced = meter.create_counter(
            "hv.ai.unpriced", description="AI calls of a model nobody gave a price, by provider"
        )
        self._voice = meter.create_histogram(
            "hv.voice.latency",
            unit="s",
            description="Voice turn stages: stt (transcription), eou, llm_ttft, tts_ttfb",
            explicit_bucket_boundaries_advisory=VOICE_BUCKETS_S,
        )
        self._webrtc = meter.create_counter(
            "hv.webrtc.events", description="LiveKit room and track events, by kind"
        )
        self._gaps = meter.create_counter(
            "hv.recording.gaps", description="Recording tracks that stopped arriving"
        )
        self._uploads = meter.create_counter(
            "hv.upload.failures", description="Uploads refused or failed, by kind and reason"
        )
        self._started = meter.create_counter(
            "hv.interviews.started", description="Interviews that started"
        )
        self._ended = meter.create_counter(
            "hv.interviews.ended", description="Interviews that ended, by outcome"
        )
        self._resumed = meter.create_counter(
            "hv.interviews.resumed",
            description="Interviews a desktop rejoined: a crash, a closed app, a dropped network",
        )
        self._proctor_events = meter.create_counter(
            "hv.proctoring.events", description="Proctoring events recorded, by source"
        )
        self._proctor_errors = meter.create_counter(
            "hv.proctoring.errors", description="Proctoring engine failures, by step"
        )
        self._questions_rejected = meter.create_counter(
            "hv.questions.rejected",
            description="AI-written questions the quality gate refused, by reason",
        )
        self._speech = meter.create_counter(
            "hv.speech.vendor",
            description="The interviewer's voice or hearing lost a vendor, or got it back",
        )

    @_never_raises
    def ai_call(self, purpose: str, provider: str, *, ok: bool, latency_ms: float) -> None:
        attributes = {"purpose": purpose, "provider": provider, "outcome": "ok" if ok else "error"}
        self._ai.record(latency_ms, attributes)

    @_never_raises
    def ai_unpriced(self, provider: str) -> None:
        self._unpriced.add(1, {"provider": provider[:_REASON_MAX]})

    @_never_raises
    def voice(self, stage: str, seconds: float) -> None:
        self._voice.record(seconds, {"stage": stage if stage in VOICE_STAGES else "other"})

    @_never_raises
    def speech_vendor(self, kind: str, vendor: str, *, available: bool) -> None:
        self._speech.add(
            1,
            {
                "kind": kind[:_REASON_MAX],
                "vendor": vendor[:_REASON_MAX],
                "state": "back" if available else "failed",
            },
        )

    @_never_raises
    def webrtc(self, kind: str) -> None:
        self._webrtc.add(1, {"kind": kind[:_REASON_MAX]})

    @_never_raises
    def recording_gap(self, track: str) -> None:
        self._gaps.add(1, {"track": track[:_REASON_MAX]})

    @_never_raises
    def upload_failed(self, kind: str, reason: str) -> None:
        self._uploads.add(1, {"kind": kind, "reason": reason[:_REASON_MAX]})

    @_never_raises
    def interview_started(self) -> None:
        self._started.add(1)

    @_never_raises
    def interview_ended(self, outcome: str) -> None:
        self._ended.add(1, {"outcome": outcome})

    @_never_raises
    def interview_resumed(self) -> None:
        self._resumed.add(1)

    @_never_raises
    def proctoring_event(self, source: str) -> None:
        self._proctor_events.add(1, {"source": source})

    @_never_raises
    def proctoring_error(self, step: str) -> None:
        self._proctor_errors.add(1, {"step": step})

    @_never_raises
    def question_rejected(self, reason: str, count: int = 1) -> None:
        self._questions_rejected.add(count, {"reason": reason[:_REASON_MAX]})


def after_commit(session: AsyncSession, action: Callable[[], None]) -> None:
    """Runs `action` once `session`'s transaction commits; a rollback drops it."""
    sync = session.sync_session
    pending: list[Callable[[], None]] | None = sync.info.get(_PENDING)
    if pending is None:
        pending = sync.info[_PENDING] = []
        event.listen(sync, "after_commit", _run_pending)
        event.listen(sync, "after_soft_rollback", _drop_pending)  # any rollback, even one
        # that never reached the database
    pending.append(action)


def _run_pending(sync: Session) -> None:
    actions = sync.info.get(_PENDING) or []
    sync.info[_PENDING] = []
    for action in actions:
        action()


def _drop_pending(sync: Session, previous: object = None) -> None:
    sync.info[_PENDING] = []


@cache
def signals() -> Signals:
    """The process's signals, on the global meter provider (a no-op until telemetry is set up;
    instruments made before then follow the provider once it is)."""
    return Signals(metrics.get_meter(METER_NAME))


_HOLDERS: dict[int, tuple[Meter, _Holder]] = {}


def _holder(meter: Meter) -> _Holder:
    found = _HOLDERS.get(id(meter))
    if found is None or found[0] is not meter:
        found = (meter, _Holder(meter))
        _HOLDERS[id(meter)] = found
    return found[1]


@dataclass(frozen=True, slots=True)
class StreamFigures:
    name: str
    length: int
    pending: int
    dead: bool


@dataclass(frozen=True, slots=True)
class BackupFigures:
    """Seconds since the last good backup and the last good test restore, or since the platform's
    first organisation when there was none yet; and whether the newest test restore failed. An
    age is None while there is nothing to protect."""

    backup_age: float | None
    restore_test_age: float | None
    restore_test_failed: bool


@dataclass(slots=True)
class _Sample:
    up: dict[str, int] = field(default_factory=dict)
    latency: dict[str, float] = field(default_factory=dict)
    streams: list[StreamFigures] = field(default_factory=list)
    outbox: tuple[int, float] | None = None
    memory: int | None = None
    backups: BackupFigures | None = None


Probe = Callable[[], Awaitable[None]]


class HealthSampler:
    """Samples the stores and queues on a timer; observable gauges report the latest sample."""

    def __init__(
        self,
        meter: Meter,
        *,
        probes: Mapping[str, Probe],
        streams: Callable[[], Awaitable[list[StreamFigures]]],
        outbox: Callable[[], Awaitable[tuple[int, float]]],
        valkey_memory: Callable[[], Awaitable[int]],
        backups: Callable[[], Awaitable[BackupFigures]] | None = None,
        timeout: float = PROBE_TIMEOUT_SECONDS,
    ) -> None:
        self._probes = dict(probes)
        self._streams = streams
        self._outbox = outbox
        self._memory = valkey_memory
        self._backups = backups
        self._timeout = timeout
        self._holder = _holder(meter)

    async def sample_once(self) -> None:
        sample = _Sample()
        for target, probe in self._probes.items():
            started = time.perf_counter()
            try:
                async with asyncio.timeout(self._timeout):
                    await probe()
            except Exception as error:  # any failure means "down"; it is logged
                log.warning("Health probe %s failed: %s", target, type(error).__name__)
                sample.up[target] = 0
            else:
                sample.up[target] = 1
                sample.latency[target] = time.perf_counter() - started
        sample.streams = await self._quietly("streams", self._streams, [])
        sample.outbox = await self._quietly("outbox", self._outbox, None)
        sample.memory = await self._quietly("valkey memory", self._memory, None)
        if self._backups is not None:
            sample.backups = await self._quietly("backups", self._backups, None)
        self._holder.sample = sample

    async def _quietly[T](self, name: str, figure: Callable[[], Awaitable[T]], fallback: T) -> T:
        try:
            async with asyncio.timeout(self._timeout):
                return await figure()
        except Exception as error:  # one missing figure leaves the others
            log.warning("Health figure %s failed: %s", name, type(error).__name__)
            return fallback

    async def run_forever(self, stop: asyncio.Event, every: float = SAMPLE_SECONDS) -> None:
        while not stop.is_set():
            await self.sample_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=every)
            except TimeoutError:
                continue


class _Holder:
    """The gauges of one meter and the sample they report: registered once, whichever sampler
    writes it (the SDK keeps a duplicate instrument's first callbacks only)."""

    def __init__(self, meter: Meter) -> None:
        self.sample = _Sample()
        gauge = meter.create_observable_gauge
        gauge("hv.probe.up", [self._up], description="1 when the store answered the probe")
        gauge("hv.probe.latency", [self._latency], unit="s", description="Probe round trip")
        gauge("hv.queue.length", [self._lengths], description="Entries in each event stream")
        gauge("hv.queue.pending", [self._pending], description="Delivered, not acknowledged")
        gauge("hv.queue.dead_letters", [self._dead], description="Events that gave up")
        gauge("hv.outbox.pending", [self._outbox_pending], description="Unpublished events")
        gauge(
            "hv.outbox.oldest_age", [self._outbox_age], unit="s", description="Oldest unpublished"
        )
        gauge("hv.valkey.memory", [self._valkey_memory], unit="By", description="Valkey memory")
        gauge("hv.backup.age", [self._backup_age], unit="s", description="Since a good backup")
        gauge("hv.restore_test.age", [self._test_age], unit="s", description="Since a good restore")
        gauge(
            "hv.restore_test.failed",
            [self._test_failed],
            description="1 when the newest test restore failed",
        )

    # Gauge callbacks: they read the latest sample, never the stores themselves.
    def _up(self, _: CallbackOptions) -> Iterable[Observation]:
        return [Observation(v, {"target": t}) for t, v in self.sample.up.items()]

    def _latency(self, _: CallbackOptions) -> Iterable[Observation]:
        return [Observation(v, {"target": t}) for t, v in self.sample.latency.items()]

    def _lengths(self, _: CallbackOptions) -> Iterable[Observation]:
        return [
            Observation(s.length, {"stream": s.name}) for s in self.sample.streams if not s.dead
        ]

    def _pending(self, _: CallbackOptions) -> Iterable[Observation]:
        return [
            Observation(s.pending, {"stream": s.name}) for s in self.sample.streams if not s.dead
        ]

    def _dead(self, _: CallbackOptions) -> Iterable[Observation]:
        return [Observation(s.length, {"stream": s.name}) for s in self.sample.streams if s.dead]

    def _outbox_pending(self, _: CallbackOptions) -> Iterable[Observation]:
        outbox = self.sample.outbox
        return [] if outbox is None else [Observation(outbox[0])]

    def _outbox_age(self, _: CallbackOptions) -> Iterable[Observation]:
        outbox = self.sample.outbox
        return [] if outbox is None else [Observation(outbox[1])]

    def _valkey_memory(self, _: CallbackOptions) -> Iterable[Observation]:
        memory = self.sample.memory
        return [] if memory is None else [Observation(memory)]

    def _backup_age(self, _: CallbackOptions) -> Iterable[Observation]:
        backups = self.sample.backups
        age = None if backups is None else backups.backup_age
        return [] if age is None else [Observation(age)]

    def _test_age(self, _: CallbackOptions) -> Iterable[Observation]:
        backups = self.sample.backups
        age = None if backups is None else backups.restore_test_age
        return [] if age is None else [Observation(age)]

    def _test_failed(self, _: CallbackOptions) -> Iterable[Observation]:
        backups = self.sample.backups
        return [] if backups is None else [Observation(int(backups.restore_test_failed))]


async def stream_figures(redis: Redis) -> list[StreamFigures]:
    """Each event stream's length and unacknowledged entries (over its consumer groups), and
    each dead-letter stream's length."""
    figures: list[StreamFigures] = []
    for pattern, dead in ((f"{STREAM_PREFIX}*", False), (f"{DEAD_PREFIX}*", True)):
        async for key in redis.scan_iter(match=pattern, count=1000, _type="stream"):
            name = key.decode() if isinstance(key, bytes) else str(key)
            pending = 0
            if not dead:
                for group in await redis.xinfo_groups(name):
                    pending += int(group.get("pending") or 0)
            figures.append(StreamFigures(name, int(await redis.xlen(name)), pending, dead))
    return sorted(figures, key=lambda figure: figure.name)


async def backup_figures(session: AsyncSession, now: datetime | None = None) -> BackupFigures:
    """The ages from `operations_health()`, which returns times and counts only."""
    row = (
        await session.execute(
            text(
                "SELECT backup_at, restore_test_at, restore_test_failed_at, protected_since"
                " FROM operations_health()"
            )
        )
    ).one()
    moment = now or datetime.now(UTC)

    def age(at: datetime | None) -> float | None:
        since = at or row.protected_since
        return None if since is None else max(0.0, (moment - since).total_seconds())

    failed = row.restore_test_failed_at
    good = row.restore_test_at
    return BackupFigures(
        backup_age=age(row.backup_at),
        restore_test_age=age(good),
        restore_test_failed=failed is not None and (good is None or failed > good),
    )


def health_sampler(db: Database, redis: Redis, storage: StorageService | None) -> HealthSampler:
    """The workers' sampler: the database, Valkey and storage probes, the queues and the outbox
    (through `platform_health()`, which returns aggregates only)."""

    async def database() -> None:
        async with db.unscoped() as session:
            await session.execute(text("SELECT 1"))

    async def valkey() -> None:
        await redis.ping()

    async def outbox() -> tuple[int, float]:
        async with db.unscoped() as session:
            row = (
                await session.execute(
                    text("SELECT outbox_pending, outbox_oldest_seconds FROM platform_health()")
                )
            ).one()
        return int(row[0]), float(row[1])

    async def backups() -> BackupFigures:
        async with db.unscoped() as session:
            return await backup_figures(session)

    async def memory() -> int:
        return int((await redis.info("memory"))["used_memory"])

    probes: dict[str, Probe] = {"database": database, "valkey": valkey}
    if storage is not None:
        probes["storage"] = storage.ping
    return HealthSampler(
        metrics.get_meter(METER_NAME),
        probes=probes,
        streams=partial(stream_figures, redis),
        outbox=outbox,
        valkey_memory=memory,
        backups=backups,
    )
