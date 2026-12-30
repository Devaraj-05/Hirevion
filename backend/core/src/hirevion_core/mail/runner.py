"""The background workers: the outbox relay, the mail, documents, screening, evaluation and
transcript consumers, the interview scheduler, and the media worker (recording continuity and
assembly).

The proctoring watcher and the `recording.gap` consumer (SP-14) run with them.
They run inside the API process (`HV_API_RUN_WORKERS`, on by default) or alone with
`uv run hv worker`. SP-18's worker takes them over later.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from functools import partial

from redis.asyncio import Redis

from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.costs import CostKeeper
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.ai.types import AiUnavailable
from hirevion_core.alerting import AlertingWatch, heartbeat_expected, load_alert_settings
from hirevion_core.careers.applications import CareersSweeper
from hirevion_core.coding.kits import TOPIC as KIT_TOPIC
from hirevion_core.coding.kits import RunnerAway, give_up_kit, handle_kit_event
from hirevion_core.coding.sandbox.queue import QueueRunner
from hirevion_core.db.session import Database, create_database
from hirevion_core.documents.consumer import (
    HELD_RETRY_IDLE_MS,
    SLOW_RETRY_IDLE_MS,
    DocumentConsumer,
    StreamConsumer,
)
from hirevion_core.documents.pipeline import DocumentServices, give_up, handle_event
from hirevion_core.documents.scan import ClamdScanner, ScanUnavailable
from hirevion_core.documents.settings import load_document_settings
from hirevion_core.evaluation.runner import (
    EVALUATION_TOPIC,
    UnfinishedEvaluations,
    give_up_evaluation,
    handle_evaluation_event,
)
from hirevion_core.governance.retention import RetentionWorker
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.interview_session.agent_watch import InterviewerWatch
from hirevion_core.interview_session.conductor import Conductor
from hirevion_core.interview_session.media import build_media
from hirevion_core.interview_session.transcripts import ABANDONED_TOPIC, handle_completed
from hirevion_core.interview_session.transcripts import TOPIC as COMPLETED_TOPIC
from hirevion_core.interviews.plan import PLAN_TOPIC, give_up_plan, handle_plan_event
from hirevion_core.interviews.scheduler import InterviewScheduler
from hirevion_core.mail.consumer import MailConsumer
from hirevion_core.mail.mailbox import BounceMailbox
from hirevion_core.mail.sender import SmtpSender
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.messages.scheduler import MessageScheduler
from hirevion_core.notifications.worker import NotificationWorker
from hirevion_core.observability import health_sampler
from hirevion_core.outbox import OutboxRelay
from hirevion_core.proctoring.service import ProctorEngine
from hirevion_core.proctoring.store import NOTED_TOPIC
from hirevion_core.proctoring.watcher import GAP_TOPIC, ProctorWatcher, handle_gap, handle_noted
from hirevion_core.recordings.settings import load_recording_settings
from hirevion_core.recordings.worker import media_workers
from hirevion_core.screening.rebuild import VectorRebuild
from hirevion_core.screening.runner import (
    SCREENING_TOPIC,
    give_up_screening,
    handle_screening_event,
)
from hirevion_core.settings import CoreSettings
from hirevion_core.storage.paths import BlobPath
from hirevion_core.storage.service import load_optional_storage
from hirevion_core.telemetry import load_telemetry_settings
from hirevion_core.texts.worker import TextWorker
from hirevion_core.webhooks.delivery import WebhookWorker

log = logging.getLogger(__name__)


class NoStorage:
    """Where no blob storage is configured: a file can't be read, so its document is retried
    and then marked failed; pasted descriptions need no storage."""

    async def put(self, path: BlobPath, data: bytes, content_type: str) -> None:
        raise RuntimeError("no blob storage is configured (AZURE_STORAGE_*)")

    async def get(self, path: BlobPath) -> bytes:
        raise RuntimeError("no blob storage is configured (AZURE_STORAGE_*)")

    async def delete(self, path: BlobPath) -> None:
        raise RuntimeError("no blob storage is configured (AZURE_STORAGE_*)")


async def run_workers(
    core: CoreSettings,
    stop: asyncio.Event,
    mail: MailSettings | None = None,
    ai: Callable[[Database], AiServices] | None = None,
) -> None:
    """Relays the outbox, sends email and processes documents until `stop` is set. `ai` takes the
    place of the configured AI (`hv load-resumes`)."""
    relay_db = create_database(core, "relay")
    app_db = create_database(core, "app")
    redis = Redis.from_url(core.valkey_url())
    storage = load_optional_storage()
    mail_settings = mail or load_mail_settings()
    alerts = load_alert_settings()
    try:
        media = build_media()
    except ValueError:
        log.exception("Interviews can't start: the media settings are invalid")
        media = None
    try:
        workers = [
            OutboxRelay(relay_db, redis).run_forever(stop),
            # The PRD section 96 gauges: probes, queues, the outbox (ADR-0069).
            health_sampler(app_db, redis, storage).run_forever(stop),
            MailConsumer(
                redis,
                SmtpSender(mail_settings),
                web_origin=mail_settings.web_origin,
                settings=mail_settings,
                db=app_db,
                at_once=mail_settings.smtp_connections,
            ).run_forever(stop),
            # What the mail server returned as undeliverable (ADR-0121).
            *(
                [BounceMailbox(app_db, mail_settings).run_forever(stop)]
                if mail_settings.bounce_pop3_host
                else []
            ),
            # Messages to candidates that were given a time (ADR-0121).
            MessageScheduler(app_db, mail_settings).run_forever(stop),
            # What the organisations' own systems asked to hear about (ADR-0127).
            WebhookWorker(app_db, mail_settings).run_forever(stop),
            # What people asked to be told by email (ADR-0152).
            NotificationWorker(app_db, mail_settings).run_forever(stop),
            # Texts to candidates who agreed to them (ADR-0153).
            TextWorker(app_db, mail_settings).run_forever(stop),
            InterviewScheduler(app_db, load_identity_settings()).run_forever(stop),
            # What each finished interview cost (ADR-0138).
            CostKeeper(app_db, PriceBook.of(load_ai_settings())).run_forever(stop),
            # Tells people directly when the alerting itself goes silent (ADR-0139).
            *(
                [AlertingWatch(redis, alerts, SmtpSender(mail_settings)).run_forever(stop)]
                if heartbeat_expected(alerts, load_telemetry_settings())
                else []
            ),
            # Server-observed proctoring state, and the recording gaps SP-12 reports (SP-14).
            ProctorWatcher(ProctorEngine(app_db, redis)).run_forever(stop),
            # Interviews that no interviewer has come to: it is sent again (ADR-0166).
            *(
                [
                    InterviewerWatch(
                        Conductor(app_db, redis, llm=None, media=media, origin="watch")
                    ).run_forever(stop)
                ]
                if media is not None
                else []
            ),
            StreamConsumer(
                redis,
                partial(handle_gap, ProctorEngine(app_db, redis)),
                topic=GAP_TOPIC,
                group="proctoring",
            ).run_forever(stop),
            # The interview's proctor summary and CRITICAL-event reminder: retried when the
            # interview's turn lock is busy.
            StreamConsumer(
                redis,
                partial(handle_noted, Conductor(app_db, redis, llm=None, origin="proctoring")),
                topic=NOTED_TOPIC,
                group="proctoring",
            ).run_forever(stop),
            # Transcript artifacts for each completed or abandoned interview (SP-09).
            *(
                StreamConsumer(
                    redis,
                    partial(handle_completed, app_db, storage),
                    topic=topic,
                    group="transcripts",
                    # The media worker reads these streams too.
                    delete_handled=False,
                ).run_forever(stop)
                for topic in (COMPLETED_TOPIC, ABANDONED_TOPIC)
            ),
            # Recording continuity and assembly (SP-12).
            *media_workers(app_db, redis, storage, load_recording_settings(), stop),
            # Retention (D5-1): expired recordings, events and report files, holds respected.
            *([RetentionWorker(app_db, storage).run_forever(stop)] if storage else []),
            # Applications from the careers pages that nobody confirmed (ADR-0151).
            *([CareersSweeper(app_db, storage).run_forever(stop)] if storage else []),
        ]
        try:
            documents = load_document_settings()
            services = DocumentServices(
                db=app_db,
                blobs=storage or NoStorage(),
                scanner=ClamdScanner(documents.clamav_host, documents.clamav_port),
                ai=ai(app_db) if ai else build_ai(load_ai_settings(), app_db),
                scan=documents.documents_scan,
            )
        except ValueError:
            # Missing AI keys or bad document settings stop documents only, not email.
            log.exception("Documents won't be processed: their services can't start")
        else:
            consumer = DocumentConsumer(
                redis,
                partial(handle_event, services),
                on_give_up=partial(give_up, services),
                retry_idle_ms=HELD_RETRY_IDLE_MS,
                at_once=documents.documents_at_once,
                outages=(AiUnavailable, ScanUnavailable),
            )
            workers.append(consumer.run_forever(stop))
            screening = StreamConsumer(
                redis,
                partial(handle_screening_event, app_db, services.ai),
                topic=SCREENING_TOPIC,
                on_give_up=partial(give_up_screening, app_db),
                retry_idle_ms=HELD_RETRY_IDLE_MS,
                at_once=documents.screening_at_once,
                outages=(AiUnavailable,),
            )
            workers.append(screening.run_forever(stop))
            # Evaluations of completed interviews (SP-10); code answers are run by the code
            # runner, a program of its own (ADR-0141).
            code_runner = QueueRunner(redis)
            evaluation = StreamConsumer(
                redis,
                partial(handle_evaluation_event, app_db, services.ai, runner=code_runner),
                topic=EVALUATION_TOPIC,
                on_give_up=partial(give_up_evaluation, app_db),
                retry_idle_ms=SLOW_RETRY_IDLE_MS,
            )
            workers.append(evaluation.run_forever(stop))
            # The ones that gave up are asked for again: no score stands in for the model's.
            workers.append(UnfinishedEvaluations(app_db).run_forever(stop))
            # Vectors of an earlier embedding model, made again (ADR-0134).
            workers.append(VectorRebuild(app_db, services.ai.embeddings).run_forever(stop))
            # Each interview's prepared questions (C8-10).
            plans = StreamConsumer(
                redis,
                partial(handle_plan_event, app_db, services.ai),
                topic=PLAN_TOPIC,
                on_give_up=partial(give_up_plan, app_db),
                retry_idle_ms=SLOW_RETRY_IDLE_MS,
            )
            workers.append(plans.run_forever(stop))
            # The tests and accepted approaches of coding questions (ADR-0142).
            kits = StreamConsumer(
                redis,
                partial(handle_kit_event, app_db, services.ai.llm, code_runner),
                topic=KIT_TOPIC,
                on_give_up=partial(give_up_kit, app_db),
                retry_idle_ms=HELD_RETRY_IDLE_MS,
                outages=(AiUnavailable, RunnerAway),
            )
            workers.append(kits.run_forever(stop))
        await asyncio.gather(*workers)
    finally:
        if storage is not None:
            await storage.aclose()
        await redis.aclose()
        await app_db.dispose()
        await relay_db.dispose()
