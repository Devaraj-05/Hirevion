"""Data-subject requests (D5-1 SP-22; PRD §83; ADR-0056): a candidate's complete data as one
export, and the erasure of all of it.

**Export.** Every table that holds the candidate's data is found from the schema itself: the
candidate row, and every table with a `candidate_id`, an `application_id` of one of their
applications, an `interview_id` of one of their interviews or an `account_id` of their portal
account (sessions, devices). So a table added later is in the export without anyone remembering
to add it (`tests/db/test_governance.py` checks the walk covers the schema).
Secrets (token and key hashes, password hashes) and the resume's embedding vector are left out;
files are listed with their path, size and SHA-256, to be fetched through the recruiter app's
audited downloads.

**Erasure.** Refused while a legal hold covers the candidate or any of their interviews; the
candidate's row is locked first, as placing a hold locks it, so the two can't race. The
candidate's files go first (resumes, recordings and their segments, evidence pictures, stored
reports, and everything under the candidate's and their interviews' storage folders), then their
documents (whose keys don't cascade), then the candidate row, which takes the rest with it. The
audit log keeps the ids, counts and the references of the requests it fulfilled (their rows go
with the candidate), never the person's details.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Table, delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, NotFound
from hirevion_core.candidate_portal.requests import reference
from hirevion_core.db.base import Base
from hirevion_core.governance.holds import candidate_held, lock_candidate
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateAccount,
    CandidateMessage,
    CandidateRequest,
    Document,
    Interview,
    MessageBatch,
    ProctorEvidence,
    Recording,
    RecordingSegment,
    ReportExport,
)
from hirevion_core.protected_details import service as protected_details
from hirevion_core.storage.paths import BlobPath

BUNDLE_VERSION = 1
# Columns never exported: secrets and machine-only data.
SECRET_COLUMNS = frozenset(
    {
        *("password_hash", "token_hash", "device_hash", "secret", "public_key", "embedding"),
        *("otp_hash", "sealed"),
    }
)
# Tables that hold no data about the person (only ids and machine state), are made from the others
# (the search's words), or are the audit log, which the organisation must keep (PRD §97) and which
# names no personal details. What an interview cost the organisation is about the organisation, and
# a notification to its staff holds only ids (ADR-0152); it goes with the candidate all the same.
NOT_PERSONAL = frozenset(
    {
        "outbox_events",
        "idempotency_keys",
        "audit_logs",
        "candidate_search",
        "interview_costs",
        "notifications",
    }
)
# How a table ties to the candidate, in order of preference.
LINKS = ("candidate_id", "application_id", "interview_id", "account_id")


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
        for column in LINKS:
            if column in table.c:
                found[name] = column
                break
    return found


@dataclass(frozen=True, slots=True)
class Subject:
    candidate_id: UUID
    applications: tuple[UUID, ...]
    interviews: tuple[UUID, ...]
    accounts: tuple[UUID, ...]

    def ids(self, column: str) -> Sequence[UUID]:
        return {
            "id": (self.candidate_id,),
            "candidate_id": (self.candidate_id,),
            "application_id": self.applications,
            "interview_id": self.interviews,
            "account_id": self.accounts,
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
    accounts = (
        await session.scalars(
            select(CandidateAccount.id).where(CandidateAccount.candidate_id == candidate_id)
        )
    ).all()
    return Subject(candidate_id, tuple(applications), tuple(interviews), tuple(accounts))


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
            add(f"timeline:{rec.track}", rec.timeline_path, None, None)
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
            # Whether there are any isn't said to who makes this copy (ADR-0143).
            "protected_details": "Shown only to the candidate, in their portal",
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
    if await lock_candidate(session, candidate_id) is None:
        raise NotFound("candidate-not-found", "No such candidate")
    if await candidate_held(session, candidate_id):
        raise Conflict("legal-hold", "A legal hold covers this candidate; release it first")
    subject = await _subject(session, candidate_id)
    requests = [
        reference(request_id)
        for request_id in (
            await session.scalars(
                select(CandidateRequest.id).where(CandidateRequest.candidate_id == candidate_id)
            )
        ).all()
    ]
    org = actor.organization_id
    listed = await _files(session, subject)
    files = 0
    for path in _paths(org, (f["path"] for f in listed)):
        await blobs.delete(path)
        files += 1
    files += await blobs.delete_prefix(org, f"candidates/{candidate_id}/")
    for interview_id in subject.interviews:
        files += await blobs.delete_prefix(org, f"interviews/{interview_id}/")
    # Documents don't cascade from the candidate: unlink them, then delete them (with any
    # pieces made from them), before the candidate row.
    own = select(Document.id).where(Document.candidate_id == candidate_id).scalar_subquery()
    await session.execute(
        update(Candidate).where(Candidate.id == candidate_id).values(resume_document_id=None)
    )
    await session.execute(
        update(Application).where(Application.candidate_id == candidate_id).values(document_id=None)
    )
    doomed = or_(Document.candidate_id == candidate_id, Document.parent_id.in_(own))
    await session.execute(update(Document).where(doomed).values(parent_id=None))
    await session.execute(delete(Document).where(Document.candidate_id == candidate_id))
    # What was written to this person alone may name them; a text sent to others too stays.
    written = (
        await session.scalars(
            select(CandidateMessage.batch_id).where(CandidateMessage.candidate_id == candidate_id)
        )
    ).all()
    await session.execute(delete(Candidate).where(Candidate.id == candidate_id))
    # Kept apart, under a key made from the person's id: nothing cascades there (ADR-0143).
    await protected_details.forget(session, org, candidate_id)
    if written:
        await session.execute(
            delete(MessageBatch).where(
                MessageBatch.id.in_(written),
                ~exists(
                    select(CandidateMessage.id).where(CandidateMessage.batch_id == MessageBatch.id)
                ),
            )
        )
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
            "requests": sorted(requests),
        },
    )
    return Erasure(candidate_id, len(subject.applications), len(subject.interviews), files)
