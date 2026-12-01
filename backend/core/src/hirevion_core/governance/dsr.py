"""Data-subject requests (D5-1 SP-22; PRD §83; ADR-0056): a candidate's complete data as one
export, and the erasure of all of it.

**Export.** Every table that holds the candidate's data is found from the schema itself: the
candidate row, and every table with a `candidate_id`, an `application_id` of one of their
applications or an `interview_id` of one of their interviews. So a table added later is in the
export without anyone remembering to add it (`test_dsr.py` checks the walk covers the schema).
Secrets (token and key hashes, password hashes) and the resume's embedding vector are left out;
files are listed with their path, size and SHA-256, to be fetched through the recruiter app's
audited downloads.

**Erasure.** Refused while a legal hold covers the candidate or any of their interviews. The
candidate's files go first (resumes, recordings and their segments, evidence pictures, stored
reports, and everything under the candidate's and their interviews' storage folders), then the
candidate row, which takes the rest with it (every key to it is ON DELETE CASCADE). The audit
log keeps the ids and counts, never the person's details.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Table, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.db.base import Base
from hirevion_core.governance.holds import candidate_held
from hirevion_core.models import (
    Application,
    Candidate,
    Document,
    Interview,
    ProctorEvidence,
    Recording,
    RecordingSegment,
    ReportExport,
)
from hirevion_core.storage.paths import BlobPath

BUNDLE_VERSION = 1
# Columns never exported: secrets and machine-only data.
SECRET_COLUMNS = frozenset(
    {"password_hash", "token_hash", "device_hash", "secret", "public_key", "embedding", "otp_hash"}
)
# Tables that hold no data about the person (only ids and machine state) or are the audit log,
# which the organisation must keep (PRD §97) and which names no personal details.
NOT_PERSONAL = frozenset({"outbox_events", "idempotency_keys", "audit_logs"})


class Blobs(Protocol):
    async def delete(self, path: BlobPath) -> None: ...

    async def delete_prefix(self, organization_id: UUID, prefix: str) -> int: ...


def _plain(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes | memoryview):
        return None
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _row(table: Table, row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        column: _plain(value)
        for column, value in row.items()
        if column not in SECRET_COLUMNS and not column.endswith("_hash")
    }


def personal_tables() -> dict[str, str]:
    """Each table that holds a candidate's data, and the column that ties it to them:
    `candidate_id`, `application_id` or `interview_id` (`id` for the candidate row itself)."""
    found: dict[str, str] = {"candidates": "id"}
    for name, table in Base.metadata.tables.items():
        if name in NOT_PERSONAL or name == "candidates":
            continue
        for column in ("candidate_id", "application_id", "interview_id"):
            if column in table.c:
                found[name] = column
                break
    return found


@dataclass(frozen=True, slots=True)
class Subject:
    candidate_id: UUID
    applications: tuple[UUID, ...]
    interviews: tuple[UUID, ...]

    def ids(self, column: str) -> Sequence[UUID]:
        return {
            "id": (self.candidate_id,),
            "candidate_id": (self.candidate_id,),
            "application_id": self.applications,
            "interview_id": self.interviews,
        }[column]


async def _subject(session: AsyncSession, candidate_id: UUID) -> Subject:
    if await session.get(Candidate, candidate_id) is None:
        raise NotFound("candidate-not-found", "No such candidate")
    applications = (
        await session.scalars(
            select(Application.id).where(Application.candidate_id == candidate_id)
        )
    ).all()
    interviews = (
        await session.scalars(select(Interview.id).where(Interview.candidate_id == candidate_id))
    ).all()
    return Subject(candidate_id, tuple(applications), tuple(interviews))


async def _files(session: AsyncSession, subject: Subject) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []

    def add(kind: str, path: str | None, size: int | None, sha256: str | None) -> None:
        if path:
            files.append({"kind": kind, "path": path, "bytes": size, "sha256": sha256})

    for doc in (
        await session.scalars(select(Document).where(Document.candidate_id == subject.candidate_id))
    ).all():
        add("document", doc.blob_path, doc.size, doc.sha256)
    if subject.interviews:
        for rec in (
            await session.scalars(
                select(Recording).where(Recording.interview_id.in_(subject.interviews))
            )
        ).all():
            add(f"recording:{rec.track}", rec.blob_path, rec.assembled_bytes, rec.assembled_sha256)
        for seg in (
            await session.scalars(
                select(RecordingSegment).where(
                    RecordingSegment.interview_id.in_(subject.interviews)
                )
            )
        ).all():
            add(f"segment:{seg.track}", seg.blob_path, seg.bytes, seg.sha256)
        for evidence in (
            await session.scalars(
                select(ProctorEvidence).where(ProctorEvidence.interview_id.in_(subject.interviews))
            )
        ).all():
            add(f"evidence:{evidence.kind}", evidence.blob_path, evidence.bytes, evidence.sha256)
    exports = select(ReportExport).where(ReportExport.candidate_id == subject.candidate_id)
    if subject.interviews:
        exports = select(ReportExport).where(
            (ReportExport.candidate_id == subject.candidate_id)
            | ReportExport.interview_id.in_(subject.interviews)
        )
    for export in (await session.scalars(exports)).all():
        add(f"report:{export.kind}", export.blob_path, export.bytes, export.sha256)
    return files


async def export_bundle(
    session: AsyncSession, actor: Actor, candidate_id: UUID, *, now: datetime
) -> dict[str, Any]:
    """Everything held about the candidate, as one JSON document; audited."""
    subject = await _subject(session, candidate_id)
    tables: dict[str, list[dict[str, Any]]] = {}
    for name, column in personal_tables().items():
        ids = subject.ids(column)
        if not ids:
            tables[name] = []
            continue
        table = Base.metadata.tables[name]
        rows = (await session.execute(select(table).where(table.c[column].in_(ids)))).mappings()
        tables[name] = [_row(table, dict(row)) for row in rows]
    files = await _files(session, subject)
    await record(
        session,
        actor,
        "candidate.data_exported",
        "candidate",
        candidate_id,
        details={"tables": sum(1 for rows in tables.values() if rows), "files": len(files)},
    )
    return {
        "version": BUNDLE_VERSION,
        "candidate_id": str(candidate_id),
        "exported_at": now.isoformat(),
        "tables": tables,
        "files": files,
        "omitted": {
            "columns": [*sorted(SECRET_COLUMNS), "*_hash"],
            "tables": sorted(NOT_PERSONAL),
        },
    }


def _paths(organization_id: UUID, stored: Iterable[str | None]) -> list[BlobPath]:
    prefix = f"{organization_id}/"
    return [BlobPath(organization_id, s.removeprefix(prefix)) for s in stored if s]


@dataclass(frozen=True, slots=True)
class Erasure:
    candidate_id: UUID
    applications: int
    interviews: int
    files: int


async def erase(
    session: AsyncSession, actor: Actor, candidate_id: UUID, *, blobs: Blobs
) -> Erasure:
    """Deletes the candidate and everything about them; refused under a legal hold. Files are
    deleted before the rows, so a failure leaves the rows to try again, never orphan files."""
    if await candidate_held(session, candidate_id):
        raise Conflict("legal-hold", "A legal hold covers this candidate; release it first")
    subject = await _subject(session, candidate_id)
    org = actor.organization_id
    listed = await _files(session, subject)
    files = 0
    for path in _paths(org, (f["path"] for f in listed)):
        await blobs.delete(path)
        files += 1
    files += await blobs.delete_prefix(org, f"candidates/{candidate_id}/")
    for interview_id in subject.interviews:
        files += await blobs.delete_prefix(org, f"interviews/{interview_id}/")
    candidate = await session.get(Candidate, candidate_id)
    if candidate is not None:
        await session.delete(candidate)
    await session.flush()
    await record(
        session,
        actor,
        "candidate.erased",
        "candidate",
        candidate_id,
        details={
            "applications": len(subject.applications),
            "interviews": len(subject.interviews),
            "files": files,
        },
    )
    return Erasure(candidate_id, len(subject.applications), len(subject.interviews), files)
