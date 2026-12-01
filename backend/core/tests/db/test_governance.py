"""Retention, legal holds and data-subject requests (D5-1 SP-22; PRD §83, §84; ADR-0056).

SP-22's exit criteria: retention deletes expired data while respecting legal holds, and every
deletion is audited; the data-subject export bundle is complete; every policy change is audited.
The seed is a finished interview with a desktop run's telemetry (four recordings, proctoring
events and their evidence), aged past its retention.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.db.base import Base
from hirevion_core.db.session import Database
from hirevion_core.governance import dsr, holds, retention
from hirevion_core.ids import uuid7
from hirevion_core.models import AuditLog, Candidate, Interview, ProctorEvent, Recording
from hirevion_core.storage.paths import BlobPath

pytestmark = pytest.mark.db

NOW = datetime.now(UTC)


class FakeBlobs:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.prefixes: list[str] = []

    async def delete(self, path: BlobPath) -> None:
        self.deleted.append(str(path))

    async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
        self.prefixes.append(f"{organization_id}/{prefix}")
        return 0


def actor(org: UUID, user: UUID) -> Actor:
    return Actor(user_id=user, organization_id=org, permissions=frozenset())


@pytest.fixture
async def scene(make_organization, make_completed_interview, add_telemetry) -> Any:
    found = await make_completed_interview(await make_organization("Govern"))
    await add_telemetry(found)
    return found


async def age(admin_engine: AsyncEngine, interview: UUID, days: int) -> None:
    """Moves the interview and its events `days` into the past."""
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE interviews SET ended_at = ended_at - make_interval(days => :d), "
                "completed_at = completed_at - make_interval(days => :d) WHERE id = :iv"
            ),
            {"d": days, "iv": interview},
        )
        await conn.execute(
            text(
                "UPDATE proctor_events SET started_at = started_at - make_interval(days => :d) "
                "WHERE interview_id = :iv"
            ),
            {"d": days, "iv": interview},
        )


async def audited(app_db: Database, org: UUID, action: str) -> list[AuditLog]:
    async with app_db.tenant(org) as session:
        return list(
            (
                await session.scalars(
                    select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.seq)
                )
            ).all()
        )


async def test_the_policy_has_prds_defaults_and_its_changes_are_audited(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    who = actor(org, scene.hiring.recruiter_id)
    async with app_db.tenant(org) as session:
        assert await retention.get_policy(session, org) == retention.CLASSES
        after = await retention.set_policy(session, who, {"screen_recordings": 30})
    assert after["screen_recordings"] == 30 and after["audit_logs"] == 365
    (entry,) = await audited(app_db, org, "retention.policy_changed")
    assert entry.details["before"]["screen_recordings"] == 90
    assert entry.details["after"]["screen_recordings"] == 30


@pytest.mark.parametrize(
    "values",
    [{"audit_logs": 100}, {"screen_recordings": 0}, {"nonsense": 5}, {"camera_recordings": "9"}],
)
async def test_a_policy_outside_the_rules_is_refused(
    scene: Any, app_db: Database, values: dict[str, Any]
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        with pytest.raises(Invalid):
            await retention.set_policy(session, actor(org, scene.hiring.recruiter_id), values)


async def test_the_sweep_deletes_expired_recordings_and_events_and_audits_each(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org, interview = scene.organization_id, scene.interview_id
    await age(admin_engine, interview, 100)
    blobs = FakeBlobs()
    async with app_db.tenant(org) as session:
        report = await retention.sweep(session, org, now=NOW, blobs=blobs)
    assert report.rows["screen_recordings"] >= 1
    assert report.rows["camera_recordings"] >= 2  # camera and mic
    assert report.rows["third_eye_recordings"] >= 1
    assert report.rows["proctor_events"] >= 1
    assert any(path.endswith("screen-1-full.webm") for path in blobs.deleted)
    async with app_db.tenant(org) as session:
        assert (await session.scalars(select(Recording))).all() == []
        assert (await session.scalars(select(ProctorEvent))).all() == []
        # The interview itself and its evaluation inputs are not a §84 class: they stay.
        assert await session.get(Interview, interview) is not None
    entries = await audited(app_db, org, "retention.deleted")
    classes = {entry.details["class"] for entry in entries}
    assert classes == {
        "screen_recordings",
        "camera_recordings",
        "third_eye_recordings",
        "proctor_events",
    }
    assert all(entry.resource_id == str(interview) for entry in entries)


async def test_nothing_is_deleted_before_its_time(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org = scene.organization_id
    await age(admin_engine, scene.interview_id, 30)
    async with app_db.tenant(org) as session:
        report = await retention.sweep(session, org, now=NOW, blobs=FakeBlobs())
    assert report.total == 0


async def test_a_legal_hold_keeps_everything_until_it_is_released(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org = scene.organization_id
    who = actor(org, scene.hiring.recruiter_id)
    await age(admin_engine, scene.interview_id, 100)
    async with app_db.tenant(org) as session:
        hold = await holds.place(
            session,
            who,
            subject_type="candidate",
            subject_id=scene.hiring.candidate_id,
            reason="Litigation: claim 2026-41",
        )
    async with app_db.tenant(org) as session:
        report = await retention.sweep(session, org, now=NOW, blobs=FakeBlobs())
    assert report.total == 0 and report.skipped_for_holds > 0
    async with app_db.tenant(org) as session:
        with pytest.raises(Conflict):
            await dsr.erase(session, who, scene.hiring.candidate_id, blobs=FakeBlobs())
    async with app_db.tenant(org) as session:
        await holds.release(session, who, hold.id, reason="Claim settled", now=NOW)
    async with app_db.tenant(org) as session:
        assert (await retention.sweep(session, org, now=NOW, blobs=FakeBlobs())).total > 0
    assert len(await audited(app_db, org, "legal_hold.placed")) == 1
    assert len(await audited(app_db, org, "legal_hold.released")) == 1


async def test_a_held_subject_cant_be_held_twice(scene: Any, app_db: Database) -> None:
    org = scene.organization_id
    who = actor(org, scene.hiring.recruiter_id)
    async with app_db.tenant(org) as session:
        await holds.place(
            session, who, subject_type="interview", subject_id=scene.interview_id, reason="Audit"
        )
    async with app_db.tenant(org) as session:
        with pytest.raises(Conflict):
            await holds.place(
                session, who, subject_type="interview", subject_id=scene.interview_id, reason="x"
            )


async def test_a_held_backlog_doesnt_stall_the_sweep_for_everyone_else(
    scene: Any,
    make_completed_interview,
    add_telemetry,
    app_db: Database,
    admin_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Held rows are left out before a batch's limit (review, 2026-12-01)."""
    org = scene.organization_id
    other = await make_completed_interview(org)
    await add_telemetry(other)
    await age(admin_engine, scene.interview_id, 100)
    await age(admin_engine, other.interview_id, 100)
    monkeypatch.setattr(retention, "BATCH", 1)
    async with app_db.tenant(org) as session:
        await holds.place(
            session,
            actor(org, scene.hiring.recruiter_id),
            subject_type="interview",
            subject_id=scene.interview_id,
            reason="Audit",
        )
    async with app_db.tenant(org) as session:
        report = await retention.sweep(session, org, now=NOW, blobs=FakeBlobs())
    assert report.rows["screen_recordings"] == 1
    async with app_db.tenant(org) as session:
        kept = (await session.scalars(select(Recording.interview_id))).all()
    assert scene.interview_id in kept
    # One batch per class: screen, one of camera and mic, and third eye went; the other stays.
    assert sum(1 for i in kept if i == other.interview_id) == 1


def test_the_export_walks_every_table_that_holds_a_candidates_data() -> None:
    """Completeness by construction: every table tied to a candidate, an application or an
    interview is in the export, except the ones named as holding no personal data."""
    tables = dsr.personal_tables()
    for name, table in Base.metadata.tables.items():
        tied = set(dsr.LINKS) & set(table.c.keys())
        if tied and name not in dsr.NOT_PERSONAL:
            assert name in tables, name
    for expected in (
        "candidates",
        "applications",
        "interviews",
        "interview_questions",
        "interview_answers",
        "transcript_segments",
        "evaluations",
        "proctor_events",
        "consents",
        "candidate_requests",
        "screening_results",
        "candidate_accounts",
        "candidate_web_sessions",
        "candidate_devices",
    ):
        assert expected in tables, expected


async def test_the_export_holds_their_data_and_files_but_no_secrets(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        bundle = await dsr.export_bundle(
            session, actor(org, scene.hiring.recruiter_id), scene.hiring.candidate_id, now=NOW
        )
    tables = bundle["tables"]
    assert tables["candidates"][0]["id"] == str(scene.hiring.candidate_id)
    assert len(tables["interviews"]) == 1 and tables["interview_answers"]
    assert tables["proctor_events"] and tables["recordings"]
    assert any(f["kind"] == "recording:screen-1" for f in bundle["files"])
    assert all("hash" not in key for rows in tables.values() for row in rows for key in row)
    (entry,) = await audited(app_db, org, "candidate.data_exported")
    assert entry.details["files"] == len(bundle["files"])


async def test_erasure_deletes_the_candidate_their_files_and_everything_tied_to_them(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org, candidate = scene.organization_id, scene.hiring.candidate_id
    # A resume, linked from the candidate and the application, and a piece made from it: the
    # documents' keys don't cascade (review, 2026-12-01).
    resume, piece = uuid7(), uuid7()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO documents (id, organization_id, kind, candidate_id, size, status, "
                "blob_path) VALUES (:id, :org, 'resume', :c, 10, 'parsed', :path)"
            ),
            {
                "id": resume,
                "org": org,
                "c": candidate,
                "path": f"{org}/candidates/{candidate}/cv.pdf",
            },
        )
        await conn.execute(
            text(
                "INSERT INTO documents (id, organization_id, kind, parent_id, size, status) "
                "VALUES (:id, :org, 'resume', :parent, 5, 'parsed')"
            ),
            {"id": piece, "org": org, "parent": resume},
        )
        await conn.execute(
            text("UPDATE candidates SET resume_document_id = :d WHERE id = :c"),
            {"d": resume, "c": candidate},
        )
        await conn.execute(
            text("UPDATE applications SET document_id = :d WHERE candidate_id = :c"),
            {"d": resume, "c": candidate},
        )
    blobs = FakeBlobs()
    async with app_db.tenant(org) as session:
        erased = await dsr.erase(
            session, actor(org, scene.hiring.recruiter_id), candidate, blobs=blobs
        )
    assert erased.interviews == 1 and erased.files > 0
    assert f"{org}/candidates/{candidate}/cv.pdf" in blobs.deleted
    assert f"{org}/candidates/{candidate}/" in blobs.prefixes
    assert f"{org}/interviews/{scene.interview_id}/" in blobs.prefixes
    async with app_db.tenant(org) as session:
        assert await session.get(Candidate, candidate) is None
        assert await session.get(Interview, scene.interview_id) is None
        assert (await session.scalars(select(Recording))).all() == []
    (entry,) = await audited(app_db, org, "candidate.erased")
    assert entry.details == {
        "applications": 1,
        "interviews": 1,
        "files": erased.files,
        "requests": [],
    }
