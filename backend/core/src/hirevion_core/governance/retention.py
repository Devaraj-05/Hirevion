"""Retention (D5-1 SP-22; PRD §84; ADR-0056): how long each class of data is kept, set by the
organisation, and the sweep (every 6 hours) that deletes what has expired.

The classes and their defaults are PRD §84's example. A recording class counts from the end of
the interview; proctoring events from the event's start; stored report files from when they were
made; the photos of an identity check from the comparison (ADR-0162). Anything a legal hold covers
(the interview, or its candidate) is skipped. Every deletion is audited per interview (or per
report file) with what went: rows and files.

Audit logs are append-only and hash-chained (`hirevion_core.audit`): the sweep never deletes
them, and their setting can't go under a year, which is what §84's "1 year+" asks.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.governance.holds import Held, active
from hirevion_core.identity_check.service import UNCOMPARED_DAYS, delete_photos
from hirevion_core.models import (
    HelpRequest,
    IdentityCheck,
    IdentityPhoto,
    Interview,
    MailDelivery,
    OrganizationSettings,
    ProblemReport,
    ProctorEvent,
    ProctorEvidence,
    Recording,
    RecordingSegment,
    ReportExport,
    WebhookDelivery,
)
from hirevion_core.models.support import KEPT_DAYS as REPORTS_KEPT_DAYS
from hirevion_core.notifications.service import forget_old
from hirevion_core.protected_details import vault as protected_details
from hirevion_core.storage.paths import BlobPath
from hirevion_core.texts.keeping import forget_old as forget_old_texts

CLASSES: dict[str, int] = {
    "screen_recordings": 90,
    "camera_recordings": 90,
    "third_eye_recordings": 90,
    "proctor_events": 90,
    "interview_reports": 365,
    "help_messages": 180,
    "identity_photos": 7,
    # How long somebody who agreed to be kept for future jobs can be found for one (ADR-0144).
    "future_jobs": 365,
    "audit_logs": 365,
}
MIN_DAYS = 1
MAX_DAYS = 3650
# The photos that show who took an interview go within days of the comparison, never years
# (ADR-0162), and after `UNCOMPARED_DAYS` when nobody compares them.
IDENTITY_MAX_DAYS = 30
AUDIT_MIN_DAYS = 365
BATCH = 200

_audit = AuditService()
log = logging.getLogger(__name__)


class Blobs(Protocol):
    async def delete(self, path: BlobPath) -> None: ...


def policy_of(stored: Mapping[str, Any] | None) -> dict[str, int]:
    """The organisation's days per class, defaults where it set none."""
    values = dict(CLASSES)
    for key, days in (stored or {}).items():
        if key in CLASSES and isinstance(days, int) and not isinstance(days, bool):
            values[key] = days
    return values


async def _settings(session: AsyncSession, organization_id: UUID) -> OrganizationSettings | None:
    return await session.get(OrganizationSettings, organization_id)


async def get_policy(session: AsyncSession, organization_id: UUID) -> dict[str, int]:
    row = await _settings(session, organization_id)
    return policy_of(row.retention if row is not None else None)


def validate(values: Mapping[str, Any]) -> dict[str, int]:
    unknown = sorted(set(values) - set(CLASSES))
    if unknown:
        raise Invalid("unknown-class", f"Unknown retention class: {unknown[0]}", field=unknown[0])
    checked: dict[str, int] = {}
    for key, days in values.items():
        if not isinstance(days, int) or isinstance(days, bool):
            raise Invalid("days", "Give whole days", field=key)
        low = AUDIT_MIN_DAYS if key == "audit_logs" else MIN_DAYS
        high = IDENTITY_MAX_DAYS if key == "identity_photos" else MAX_DAYS
        if not low <= days <= high:
            raise Invalid("days", f"Keep it between {low} and {high} days", field=key)
        checked[key] = days
    return checked


async def set_policy(
    session: AsyncSession, actor: Actor, values: Mapping[str, Any]
) -> dict[str, int]:
    """Stores the organisation's days per class (all classes, whole days); audited."""
    checked = validate(values)
    from hirevion_core.proctoring.admin import locked_settings

    row = await locked_settings(session, actor.organization_id)
    before = policy_of(row.retention)
    after = {**before, **checked}
    row.retention, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "retention.policy_changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": after},
    )
    return after


RECORDING_CLASSES: dict[str, Any] = {
    "screen_recordings": Recording.track.like("screen-%"),
    "camera_recordings": or_(
        Recording.track.in_(("camera", "mic")), Recording.track.like("conversation-audio-%")
    ),
    "third_eye_recordings": Recording.track.like("third-eye-%"),
}


@dataclass
class SweepReport:
    """What one organisation's sweep deleted, per class: rows and files."""

    rows: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    files: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    skipped_for_holds: int = 0

    @property
    def total(self) -> int:
        return sum(self.rows.values())


def _ended_before(cutoff: datetime) -> Any:
    return func.coalesce(Interview.ended_at, Interview.completed_at) < cutoff


def _free(held: Held) -> list[Any]:
    """Interviews no hold covers, as SQL: held rows are left out before a batch's limit, so a
    large held backlog can't fill every batch and stall the sweep (review, 2026-12-01)."""
    conditions: list[Any] = []
    if held.interviews:
        conditions.append(Interview.id.notin_(held.interviews))
    if held.candidates:
        conditions.append(Interview.candidate_id.notin_(held.candidates))
    return conditions


def _held(held: Held) -> Any:
    clauses = []
    if held.interviews:
        clauses.append(Interview.id.in_(held.interviews))
    if held.candidates:
        clauses.append(Interview.candidate_id.in_(held.candidates))
    return or_(*clauses) if clauses else None


async def _count_held(session: AsyncSession, statement: Any, held: Held) -> int:
    condition = _held(held)
    if condition is None:
        return 0
    return int(await session.scalar(statement.where(condition)) or 0)


async def _delete_files(blobs: Blobs, paths: list[BlobPath]) -> int:
    for path in paths:
        await blobs.delete(path)
    return len(paths)


def _path(organization_id: UUID, stored: str | None) -> BlobPath | None:
    """A stored blob path (`{org}/...`) as a `BlobPath`."""
    if not stored:
        return None
    prefix = f"{organization_id}/"
    return BlobPath(organization_id, stored.removeprefix(prefix))


async def _note(
    session: AsyncSession, organization_id: UUID, kind: str, resource: UUID, details: dict[str, Any]
) -> None:
    await _audit.append(
        session,
        organization_id,
        AuditEntry(
            action="retention.deleted",
            resource_type=kind,
            resource_id=str(resource),
            details=details,
        ),
    )


async def delete_recording(
    session: AsyncSession, organization_id: UUID, recording: Recording, blobs: Blobs
) -> tuple[int, int]:
    """Deletes one track: its files first (a failure leaves the rows to try again), then its rows.
    Returns how many segments and files went. The caller audits it."""
    mine = (
        RecordingSegment.interview_id == recording.interview_id,
        RecordingSegment.track == recording.track,
    )
    segments = (await session.scalars(select(RecordingSegment.blob_path).where(*mine))).all()
    stored = (recording.blob_path, recording.timeline_path, *segments)
    paths = [p for p in (_path(organization_id, s) for s in stored) if p is not None]
    files = await _delete_files(blobs, paths)
    await session.execute(delete(RecordingSegment).where(*mine))
    await session.delete(recording)
    return len(segments), files


async def delete_pictures(
    session: AsyncSession, organization_id: UUID, interview_id: UUID, capture: str, blobs: Blobs
) -> int:
    """Deletes the still pictures of one kind (`screen`, `camera`, `third_eye`) that were kept as
    evidence in an interview; the events themselves stay."""
    mine = (
        ProctorEvidence.interview_id == interview_id,
        ProctorEvidence.kind == "screenshot",
        ProctorEvidence.ref["capture"].astext == capture,
    )
    stored = (await session.scalars(select(ProctorEvidence.blob_path).where(*mine))).all()
    files = await _delete_files(
        blobs, [p for p in (_path(organization_id, s) for s in stored) if p is not None]
    )
    await session.execute(delete(ProctorEvidence).where(*mine))
    return files


async def _recordings(
    session: AsyncSession,
    organization_id: UUID,
    klass: str,
    cutoff: datetime,
    held: Held,
    blobs: Blobs,
    report: SweepReport,
) -> None:
    expired = (_ended_before(cutoff), RECORDING_CLASSES[klass])
    report.skipped_for_holds += await _count_held(
        session,
        select(func.count())
        .select_from(Recording)
        .join(Interview, Interview.id == Recording.interview_id)
        .where(*expired),
        held,
    )
    rows = (
        await session.scalars(
            select(Recording)
            .join(Interview, Interview.id == Recording.interview_id)
            .where(*expired, *_free(held))
            .order_by(Recording.id)
            .limit(BATCH)
        )
    ).all()
    per_interview: dict[UUID, dict[str, int]] = defaultdict(lambda: {"recordings": 0, "files": 0})
    for recording in rows:
        segments, files = await delete_recording(session, organization_id, recording, blobs)
        tally = per_interview[recording.interview_id]
        tally["recordings"] += 1
        tally["files"] += files
        report.rows[klass] += 1 + segments
        report.files[klass] += files
    for interview_id, tally in per_interview.items():
        await _note(session, organization_id, "interview", interview_id, {"class": klass, **tally})


async def _events(
    session: AsyncSession,
    organization_id: UUID,
    cutoff: datetime,
    held: Held,
    blobs: Blobs,
    report: SweepReport,
) -> None:
    klass = "proctor_events"
    report.skipped_for_holds += await _count_held(
        session,
        select(func.count())
        .select_from(ProctorEvent)
        .join(Interview, Interview.id == ProctorEvent.interview_id)
        .where(ProctorEvent.started_at < cutoff),
        held,
    )
    rows = (
        await session.execute(
            select(ProctorEvent.id, ProctorEvent.interview_id)
            .join(Interview, Interview.id == ProctorEvent.interview_id)
            .where(ProctorEvent.started_at < cutoff, *_free(held))
            .order_by(ProctorEvent.id)
            .limit(BATCH * 5)
        )
    ).all()
    doomed: dict[UUID, list[UUID]] = defaultdict(list)
    for event_id, interview_id in rows:
        doomed[interview_id].append(event_id)
    for interview_id, event_ids in doomed.items():
        evidence = (
            await session.scalars(
                select(ProctorEvidence.blob_path).where(
                    ProctorEvidence.proctor_event_id.in_(event_ids)
                )
            )
        ).all()
        paths = [p for p in (_path(organization_id, e) for e in evidence) if p is not None]
        files = await _delete_files(blobs, paths)
        # Evidence and reviews go with their events (ON DELETE CASCADE).
        await session.execute(delete(ProctorEvent).where(ProctorEvent.id.in_(event_ids)))
        report.rows[klass] += len(event_ids)
        report.files[klass] += files
        await _note(
            session,
            organization_id,
            "interview",
            interview_id,
            {"class": klass, "events": len(event_ids), "files": files},
        )


async def _reports(
    session: AsyncSession,
    organization_id: UUID,
    cutoff: datetime,
    held: Held,
    blobs: Blobs,
    report: SweepReport,
) -> None:
    klass = "interview_reports"
    owner = func.coalesce(ReportExport.candidate_id, Interview.candidate_id)
    covered = []
    if held.interviews:
        covered.append(ReportExport.interview_id.in_(held.interviews))
    if held.candidates:
        covered.append(owner.in_(held.candidates))
    base = (
        select(ReportExport)
        .outerjoin(Interview, Interview.id == ReportExport.interview_id)
        .where(ReportExport.created_at < cutoff)
    )
    if covered:
        report.skipped_for_holds += int(
            await session.scalar(
                select(func.count())
                .select_from(ReportExport)
                .outerjoin(Interview, Interview.id == ReportExport.interview_id)
                .where(ReportExport.created_at < cutoff, or_(*covered))
            )
            or 0
        )
        # NULLs (a file with no interview or candidate) are not covered: coalesce to keep them.
        base = base.where(~func.coalesce(or_(*covered), False))
    for export in (await session.scalars(base.order_by(ReportExport.id).limit(BATCH))).all():
        path = _path(organization_id, export.blob_path)
        files = await _delete_files(blobs, [path] if path else [])
        await session.delete(export)
        report.rows[klass] += 1
        report.files[klass] += files
        await _note(
            session,
            organization_id,
            "report_export",
            export.id,
            {"class": klass, "kind": export.kind, "files": files},
        )


async def sweep(
    session: AsyncSession, organization_id: UUID, *, now: datetime, blobs: Blobs
) -> SweepReport:
    """Deletes what the organisation's policy says has expired, skipping held subjects; call it
    inside `Database.tenant(organization_id)`. One batch per class: the next run takes more."""
    policy = await get_policy(session, organization_id)
    held = await active(session)
    report = SweepReport()
    await _staff_deliveries(session, now - timedelta(days=DELIVERY_DAYS))
    await _webhook_log(session, now - timedelta(days=WEBHOOK_DAYS))
    await forget_old(session, now)
    await forget_old_texts(session, now)
    await protected_details.expire(session, now.date())
    for klass in RECORDING_CLASSES:
        cutoff = now - timedelta(days=policy[klass])
        await _recordings(session, organization_id, klass, cutoff, held, blobs, report)
    await _events(
        session,
        organization_id,
        now - timedelta(days=policy["proctor_events"]),
        held,
        blobs,
        report,
    )
    await _reports(
        session,
        organization_id,
        now - timedelta(days=policy["interview_reports"]),
        held,
        blobs,
        report,
    )
    await _help(
        session, organization_id, now - timedelta(days=policy["help_messages"]), held, report
    )
    await _problem_reports(session, organization_id, now, held, report)
    await _identity_photos(
        session, organization_id, policy["identity_photos"], now, held, blobs, report
    )
    return report


async def _identity_photos(
    session: AsyncSession,
    organization_id: UUID,
    days: int,
    now: datetime,
    held: Held,
    blobs: Blobs,
    report: SweepReport,
) -> None:
    """The photos of a check, `days` after a person compared them, or 30 days after the interview
    when nobody did. What they recorded stays with the interview."""
    klass = "identity_photos"
    over = func.coalesce(Interview.ended_at, Interview.completed_at, Interview.expires_at)
    due = (
        exists(select(IdentityPhoto.id).where(IdentityPhoto.check_id == IdentityCheck.id)),
        or_(
            IdentityCheck.decided_at < now - timedelta(days=days),
            and_(
                IdentityCheck.decided_at.is_(None),
                over < now - timedelta(days=UNCOMPARED_DAYS),
            ),
        ),
    )
    report.skipped_for_holds += await _count_held(
        session,
        select(func.count())
        .select_from(IdentityCheck)
        .join(Interview, Interview.id == IdentityCheck.interview_id)
        .where(*due),
        held,
    )
    rows = await session.scalars(
        select(IdentityCheck.interview_id)
        .join(Interview, Interview.id == IdentityCheck.interview_id)
        .where(*due, *_free(held))
        .order_by(IdentityCheck.id)
        .limit(BATCH)
    )
    for interview_id in rows.all():
        files = await delete_photos(session, interview_id, blobs, now)
        report.rows[klass] += files
        report.files[klass] += files
        await _note(
            session, organization_id, "interview", interview_id, {"class": klass, "files": files}
        )


async def _help(
    session: AsyncSession,
    organization_id: UUID,
    cutoff: datetime,
    held: Held,
    report: SweepReport,
) -> None:
    """What candidates wrote when they asked a person for help, and what they were told
    (ADR-0116). The interview's history still says that they asked."""
    klass = "help_messages"
    old = HelpRequest.created_at < cutoff
    report.skipped_for_holds += await _count_held(
        session,
        select(func.count())
        .select_from(HelpRequest)
        .join(Interview, Interview.id == HelpRequest.interview_id)
        .where(old),
        held,
    )
    rows = (
        await session.execute(
            select(HelpRequest.id, HelpRequest.interview_id)
            .join(Interview, Interview.id == HelpRequest.interview_id)
            .where(old, *_free(held))
            .order_by(HelpRequest.id)
            .limit(BATCH)
        )
    ).all()
    for request_id, interview_id in rows:
        # The messages go with it (ON DELETE CASCADE).
        await session.execute(delete(HelpRequest).where(HelpRequest.id == request_id))
        report.rows[klass] += 1
        await _note(
            session, organization_id, "interview", interview_id, {"class": klass, "rows": 1}
        )


async def _problem_reports(
    session: AsyncSession, organization_id: UUID, now: datetime, held: Held, report: SweepReport
) -> None:
    """Technical problems that candidates reported, with the app's log: a month, whatever the
    organisation keeps its interviews for (ADR-0174)."""
    klass = "problem_reports"
    old = ProblemReport.created_at < now - timedelta(days=REPORTS_KEPT_DAYS)
    report.skipped_for_holds += await _count_held(
        session,
        select(func.count())
        .select_from(ProblemReport)
        .join(Interview, Interview.id == ProblemReport.interview_id)
        .where(old),
        held,
    )
    rows = (
        await session.execute(
            select(ProblemReport.id, ProblemReport.interview_id)
            .join(Interview, Interview.id == ProblemReport.interview_id)
            .where(old, *_free(held))
            .order_by(ProblemReport.id)
            .limit(BATCH)
        )
    ).all()
    for report_id, interview_id in rows:
        await session.execute(delete(ProblemReport).where(ProblemReport.id == report_id))
        report.rows[klass] += 1
        await _note(
            session, organization_id, "interview", interview_id, {"class": klass, "rows": 1}
        )


DELIVERY_DAYS = 90
WEBHOOK_DAYS = 30


async def _staff_deliveries(session: AsyncSession, cutoff: datetime) -> None:
    """The states of emails to the organisation's own people (a sign-in link, a reset), which
    nobody looks back at. A candidate's stay with the candidate and go with them."""
    await session.execute(
        delete(MailDelivery).where(
            MailDelivery.candidate_id.is_(None), MailDelivery.created_at < cutoff
        )
    )


async def _webhook_log(session: AsyncSession, cutoff: datetime) -> None:
    """What was sent to the organisation's own systems (ids only), and what they answered."""
    await session.execute(delete(WebhookDelivery).where(WebhookDelivery.created_at < cutoff))


async def organizations(db: Any) -> list[UUID]:
    """The active organisations (a cross-tenant function, like the scheduler's)."""
    from sqlalchemy import text

    async with db.unscoped() as session:
        rows = await session.execute(text("SELECT organization_id FROM retention_organizations()"))
        return [row.organization_id for row in rows]


class RetentionWorker:
    """Sweeps every active organisation every `interval` seconds (6 hours): the sweep is
    idempotent and takes a batch per class, so a backlog drains over a few runs."""

    def __init__(self, db: Any, blobs: Blobs, interval: float = 6 * 3600) -> None:
        self._db, self._blobs, self._interval = db, blobs, interval

    async def run_once(self, now: datetime) -> dict[UUID, SweepReport]:
        reports: dict[UUID, SweepReport] = {}
        for organization_id in await organizations(self._db):
            try:
                async with self._db.tenant(organization_id) as session:
                    reports[organization_id] = await sweep(
                        session, organization_id, now=now, blobs=self._blobs
                    )
            except Exception:
                log.exception("Retention couldn't sweep organisation %s", organization_id)
        return reports

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                reports = await self.run_once(datetime.now(UTC))
                deleted = sum(report.total for report in reports.values())
                if deleted:
                    log.info("Retention deleted %d expired rows", deleted)
            except Exception:
                log.exception("The retention sweep failed; retrying")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)
