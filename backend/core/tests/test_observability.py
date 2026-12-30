"""The PRD §96 signals as OpenTelemetry metrics (SP-23 D7-4, ADR-0069)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from hirevion_core.observability import (
    BackupFigures,
    HealthSampler,
    Signals,
    StreamFigures,
    backup_figures,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


def collected(reader: InMemoryMetricReader) -> dict[str, list[tuple[dict[str, Any], Any]]]:
    """Each metric's points as (attributes, value): a sum's value or a histogram's count."""
    found: dict[str, list[tuple[dict[str, Any], Any]]] = {}
    data = reader.get_metrics_data()
    assert data is not None
    for resource in data.resource_metrics:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                for point in metric.data.data_points:
                    value = getattr(point, "value", None)
                    if value is None:
                        value = point.count
                    found.setdefault(metric.name, []).append((dict(point.attributes), value))
    return found


@pytest.fixture
def reader() -> InMemoryMetricReader:
    return InMemoryMetricReader()


@pytest.fixture
def signals(reader: InMemoryMetricReader) -> Signals:
    return Signals(MeterProvider(metric_readers=[reader]).get_meter("hirevion"))


def test_each_signal_is_recorded_with_its_attributes(
    signals: Signals, reader: InMemoryMetricReader
) -> None:
    signals.ai_call("screening.rank", "openrouter", ok=True, latency_ms=840)
    signals.ai_call("screening.rank", "openrouter", ok=False, latency_ms=30_000)
    signals.voice("stt", 0.31)
    signals.voice("tts_ttfb", 0.42)
    signals.webrtc("candidate_left")
    signals.recording_gap("screen")
    signals.upload_failed("document", "unreadable")
    signals.interview_started()
    signals.interview_ended("completed")
    signals.interview_resumed()
    signals.proctoring_event("server")
    signals.proctoring_error("publish")
    signals.speech_vendor("voice", "elevenlabs", available=False)
    signals.speech_vendor("voice", "elevenlabs", available=True)
    found = collected(reader)
    assert sorted(found["hv.ai.latency"], key=str) == sorted(
        [
            ({"purpose": "screening.rank", "provider": "openrouter", "outcome": "ok"}, 1),
            ({"purpose": "screening.rank", "provider": "openrouter", "outcome": "error"}, 1),
        ],
        key=str,
    )
    assert {a["stage"] for a, _ in found["hv.voice.latency"]} == {"stt", "tts_ttfb"}
    assert found["hv.webrtc.events"] == [({"kind": "candidate_left"}, 1)]
    assert found["hv.recording.gaps"] == [({"track": "screen"}, 1)]
    assert found["hv.upload.failures"] == [({"kind": "document", "reason": "unreadable"}, 1)]
    assert found["hv.interviews.started"] == [({}, 1)]
    assert found["hv.interviews.ended"] == [({"outcome": "completed"}, 1)]
    assert found["hv.interviews.resumed"] == [({}, 1)]
    assert found["hv.proctoring.events"] == [({"source": "server"}, 1)]
    assert found["hv.proctoring.errors"] == [({"step": "publish"}, 1)]
    speech = {"kind": "voice", "vendor": "elevenlabs"}
    assert sorted(found["hv.speech.vendor"], key=str) == [
        ({**speech, "state": "back"}, 1),
        ({**speech, "state": "failed"}, 1),
    ]


def test_a_voice_stage_or_failure_reason_outside_the_known_set_is_grouped() -> None:
    reader = InMemoryMetricReader()
    signals = Signals(MeterProvider(metric_readers=[reader]).get_meter("hirevion"))
    signals.voice("something-new", 1.0)
    signals.upload_failed("document", "x" * 200)
    found = collected(reader)
    assert found["hv.voice.latency"][0][0] == {"stage": "other"}
    assert len(found["hv.upload.failures"][0][0]["reason"]) <= 40


async def test_the_sampler_reports_probes_queues_and_the_outbox(
    reader: InMemoryMetricReader,
) -> None:
    async def fine() -> None:
        return None

    async def broken() -> None:
        raise OSError("refused")

    async def slow() -> None:
        await asyncio.sleep(5)

    async def streams() -> list[StreamFigures]:
        return [
            StreamFigures("hv:events:mail", length=4, pending=2, dead=False),
            StreamFigures("hv:dead:mail", length=1, pending=0, dead=True),
        ]

    async def outbox() -> tuple[int, float]:
        return 7, 42.0

    async def memory() -> int:
        return 1_048_576

    sampler = HealthSampler(
        MeterProvider(metric_readers=[reader]).get_meter("hirevion"),
        probes={"database": fine, "valkey": broken, "storage": slow},
        streams=streams,
        outbox=outbox,
        valkey_memory=memory,
        timeout=0.2,
    )
    await sampler.sample_once()
    found = collected(reader)
    up = {a["target"]: v for a, v in found["hv.probe.up"]}
    assert up == {"database": 1, "valkey": 0, "storage": 0}
    assert {a["target"] for a, _ in found["hv.probe.latency"]} == {"database"}
    assert found["hv.queue.length"] == [({"stream": "hv:events:mail"}, 4)]
    assert found["hv.queue.pending"] == [({"stream": "hv:events:mail"}, 2)]
    assert found["hv.queue.dead_letters"] == [({"stream": "hv:dead:mail"}, 1)]
    assert found["hv.outbox.pending"] == [({}, 7)]
    assert found["hv.outbox.oldest_age"] == [({}, 42.0)]
    assert found["hv.valkey.memory"] == [({}, 1_048_576)]


async def test_the_sampler_reports_how_old_the_last_good_backup_is(
    reader: InMemoryMetricReader,
) -> None:
    """From `operations_health()`; without any backup, the data's age stands in (ADR-0139)."""
    now = datetime(2026, 12, 23, 12, tzinfo=UTC)
    row = SimpleNamespace(
        backup_at=None,
        restore_test_at=now - timedelta(hours=2),
        restore_test_failed_at=now - timedelta(hours=1),
        protected_since=now - timedelta(days=2),
    )

    class Session:
        async def execute(self, _: object) -> Any:
            return SimpleNamespace(one=lambda: row)

    async def backups() -> BackupFigures:
        return await backup_figures(cast("AsyncSession", Session()), now)

    async def none() -> list[StreamFigures]:
        return []

    async def outbox() -> tuple[int, float]:
        return 0, 0.0

    async def memory() -> int:
        return 1

    sampler = HealthSampler(
        MeterProvider(metric_readers=[reader]).get_meter("hirevion"),
        probes={},
        streams=none,
        outbox=outbox,
        valkey_memory=memory,
        backups=backups,
    )
    await sampler.sample_once()
    found = collected(reader)
    assert found["hv.backup.age"] == [({}, 2 * 86_400)]
    assert found["hv.restore_test.age"] == [({}, 7_200)]
    assert found["hv.restore_test.failed"] == [({}, 1)]
    # A good test after the failure ends it; an installation without data has no age.
    row.restore_test_failed_at = now - timedelta(hours=3)
    row.protected_since = None
    later = await backups()
    assert (later.restore_test_failed, later.backup_age) == (False, None)


async def test_a_failing_figure_leaves_the_others_reported(reader: InMemoryMetricReader) -> None:
    async def fine() -> None:
        return None

    async def broken_streams() -> list[StreamFigures]:
        raise OSError("no valkey")

    async def outbox() -> tuple[int, float]:
        return 0, 0.0

    async def broken_memory() -> int:
        raise OSError("no valkey")

    sampler = HealthSampler(
        MeterProvider(metric_readers=[reader]).get_meter("hirevion"),
        probes={"database": fine},
        streams=broken_streams,
        outbox=outbox,
        valkey_memory=broken_memory,
        timeout=0.2,
    )
    await sampler.sample_once()
    found = collected(reader)
    assert found["hv.probe.up"] == [({"target": "database"}, 1)]
    assert found["hv.outbox.pending"] == [({}, 0)]
    assert "hv.queue.length" not in found and "hv.valkey.memory" not in found


class FakeRedis:
    """Streams, their consumer groups and Valkey's memory figure."""

    def __init__(self) -> None:
        self.streams = {"hv:events:mail": 3, "hv:events:evaluation": 0, "hv:dead:mail": 2}
        self.groups = {
            "hv:events:mail": [{"name": "mail", "pending": 1}, {"name": "x", "pending": 2}]
        }

    async def scan_iter(self, match: str, count: int, _type: str) -> AsyncIterator[bytes]:
        prefix = match.rstrip("*")
        for name in self.streams:
            if name.startswith(prefix):
                yield name.encode()

    async def xlen(self, name: str) -> int:
        return self.streams[name]

    async def xinfo_groups(self, name: str) -> list[dict[str, Any]]:
        return self.groups.get(name, [])


async def test_stream_figures_sum_each_streams_unacknowledged_entries() -> None:
    from hirevion_core.observability import stream_figures

    found = await stream_figures(FakeRedis())  # type: ignore[arg-type]
    assert found == [
        StreamFigures("hv:dead:mail", 2, 0, dead=True),
        StreamFigures("hv:events:evaluation", 0, 0, dead=False),
        StreamFigures("hv:events:mail", 3, 3, dead=False),
    ]


def test_latency_buckets_fit_the_alert_thresholds(
    signals: Signals, reader: InMemoryMetricReader
) -> None:
    signals.ai_call("x", "y", ok=True, latency_ms=3500)
    signals.voice("stt", 0.3)
    bounds = {}
    data = reader.get_metrics_data()
    assert data is not None
    for resource in data.resource_metrics:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                bounds[metric.name] = tuple(metric.data.data_points[0].explicit_bounds)
    assert bounds["hv.ai.latency"][:6] == (100, 250, 500, 1000, 2000, 3000)
    assert 4000 in bounds["hv.ai.latency"] and bounds["hv.ai.latency"][-1] >= 60_000
    assert (
        bounds["hv.voice.latency"][:4] == (0.05, 0.1, 0.2, 0.3)
        and 1.0 in bounds["hv.voice.latency"]
    )


def test_a_metric_that_fails_never_fails_the_work(
    signals: Signals, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("exporter fault")

    monkeypatch.setattr(signals._ai, "record", broken)  # the instrument itself
    signals.ai_call("x", "y", ok=True, latency_ms=1)  # no exception


async def test_a_second_sampler_on_the_same_meter_takes_over_its_gauges(
    reader: InMemoryMetricReader,
) -> None:
    meter = MeterProvider(metric_readers=[reader]).get_meter("hirevion")

    def sampler(answer: Callable[[], Awaitable[None]]) -> HealthSampler:
        async def none() -> list[StreamFigures]:
            return []

        async def outbox() -> tuple[int, float]:
            return 0, 0.0

        async def memory() -> int:
            return 1

        return HealthSampler(
            meter, probes={"database": answer}, streams=none, outbox=outbox, valkey_memory=memory
        )

    async def fine() -> None:
        return None

    async def down() -> None:
        raise OSError("down")

    await sampler(fine).sample_once()
    await sampler(down).sample_once()
    assert collected(reader)["hv.probe.up"] == [({"target": "database"}, 0)]


async def test_after_commit_runs_on_commit_and_never_after_a_rollback() -> None:
    """As in `lifecycle.transition`, inside a transaction that commits or rolls back."""
    import contextlib

    from sqlalchemy.ext.asyncio import AsyncSession

    from hirevion_core.observability import after_commit

    ran: list[str] = []
    async with AsyncSession() as session:
        async with session.begin():
            after_commit(session, lambda: ran.append("kept"))
        with contextlib.suppress(RuntimeError):
            async with session.begin():
                after_commit(session, lambda: ran.append("rolled back"))
                raise RuntimeError("the transaction fails")
        async with session.begin():
            pass
    assert ran == ["kept"]
