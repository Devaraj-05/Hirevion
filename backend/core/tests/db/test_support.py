"""Support tools against the database (SP-23, ADR-0174): a candidate's problem report, the technical
history of an interview, and that neither says anything about how the candidate did."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.db.session import Database
from hirevion_core.governance.dsr import export_bundle
from hirevion_core.governance.holds import place, release
from hirevion_core.governance.retention import sweep
from hirevion_core.models import (
    AiInvocation,
    AppCheck,
    Candidate,
    Interview,
    Notification,
    ProblemReport,
    Recording,
    RecordingSegment,
    SystemCheckResult,
    ThirdEyePairing,
)
from hirevion_core.support import diagnostics, reports

from .test_conductor import CANDIDATE, Blobs, MakeOrganization, Scene, invited
from .test_listening_conductor import under_way

pytestmark = pytest.mark.db

LOG = "2026-12-31T09:00:00Z recording: screen stopped: device lost"


async def send(db: Database, scene: Scene, now: datetime | None = None, **says: Any) -> UUID:
    async with db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        sent = await reports.send(
            session,
            interview,
            **{
                "note": "The screen went black",
                "log": LOG,
                "client": "app",
                "app_version": "1.4.0",
                "os": "Windows 11",
                "agreed_to": reports.WORDS_VERSION,
                **says,
            },
            by=CANDIDATE,
            now=now or datetime.now(UTC),
        )
        return sent.id


def everything(user: UUID) -> ResourceScope:
    return ResourceScope(user, organization_wide=True, team_ids=frozenset())


async def test_a_report_has_a_reference_and_its_people_are_told(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    first, second = await send(app_db, scene), await send(app_db, scene, note="")
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        rows = [await session.get_one(ProblemReport, i) for i in (first, second)]
        assert [reports.reference_of(interview, row) for row in rows] == [
            f"IV-{interview.number:04d}-1",
            f"IV-{interview.number:04d}-2",
        ]
        assert rows[0].interview_status == interview.status
        told = (
            await session.scalars(
                select(Notification).where(Notification.kind == "problem_reported")
            )
        ).all()
        assert {row.interview_id for row in told} == {scene.interview_id}
        # What the candidate wrote stays in the report.
        assert "black" not in str([row.data for row in told])


async def test_personal_data_is_removed_once_more_and_the_log_is_bounded(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    leaky = "start\x00 asha@example.test token=abcdef123456 Bearer abcdefgh12345678\n"
    sent = await send(app_db, scene, log=leaky + "x\n" * reports.LOG_MAX + "the last line")
    async with app_db.tenant(org) as session:
        row = await session.get_one(ProblemReport, sent)
        assert len(row.log) <= reports.LOG_MAX and row.shortened
        # The end is what matters: that is when it went wrong.
        assert row.log.endswith("the last line") and "\x00" not in row.log
    sent = await send(app_db, scene, log=leaky)
    async with app_db.tenant(org) as session:
        row = await session.get_one(ProblemReport, sent)
        assert not row.shortened and row.log.startswith("start")
        for secret in ("asha@example.test", "abcdef123456", "abcdefgh12345678"):
            assert secret not in row.log


@pytest.mark.parametrize(
    ("says", "code"),
    [
        ({"agreed_to": ""}, "not-agreed"),
        ({"agreed_to": "0"}, "not-agreed"),
        ({"note": " ", "log": " \n"}, "nothing-to-send"),
        ({"note": "x" * (reports.NOTE_MAX + 1)}, "note-too-long"),
    ],
)
async def test_nothing_is_kept_without_agreement_or_content(
    app_db: Database,
    make_hiring: Any,
    make_organization: MakeOrganization,
    says: dict[str, Any],
    code: str,
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    with pytest.raises(Invalid) as refused:
        await send(app_db, scene, **says)
    assert refused.value.code == code
    async with app_db.tenant(org) as session:
        assert not (await session.scalars(select(ProblemReport))).all()


async def test_an_interview_keeps_a_limited_number(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    for _ in range(reports.REPORTS_MAX):
        await send(app_db, scene)
    with pytest.raises(Conflict) as refused:
        await send(app_db, scene)
    assert refused.value.code == "too-many-reports"


async def test_only_who_reaches_the_interview_reads_and_closes_it(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_hiring: Any,
    make_user: Any,
    make_organization: MakeOrganization,
) -> None:
    org, other = await make_organization("Acme"), await make_organization("Other")
    scene = await invited(app_db, make_hiring, org)
    sent = await send(app_db, scene)
    colleague = await make_user(org, roles=["recruiter"])
    now = datetime.now(UTC)
    own = ResourceScope(colleague, organization_wide=False, team_ids=frozenset())
    async with app_db.tenant(org) as session:
        with pytest.raises(NotFound):
            await reports.get(session, sent, own)
    async with app_db.tenant(other) as session:
        with pytest.raises(NotFound):
            await reports.get(session, sent, everything(colleague))
    actor: Actor = scene.recruiter
    async with app_db.tenant(org) as session:
        row, _ = await reports.get(session, sent, everything(actor.user_id))
        assert await reports.read_log(session, actor, row) == LOG
        await reports.close(session, actor, row, now=now)
        await reports.close(session, actor, row, now=now + timedelta(hours=1))
        assert (row.closed_at, row.closed_by) == (now, actor.user_id)
    async with admin_engine.connect() as conn:
        actions = await conn.scalars(
            text(
                "SELECT action FROM audit_logs WHERE organization_id = :o "
                "AND action LIKE 'problem_report.%' ORDER BY id"
            ),
            {"o": org},
        )
        assert sorted(actions) == [
            "problem_report.closed",
            "problem_report.log_viewed",
            "problem_report.sent",
        ]


async def test_it_is_in_the_persons_export_and_goes_after_a_month(
    app_db: Database, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    scene = await invited(app_db, make_hiring, org)
    now = datetime.now(UTC)
    await send(app_db, scene, now)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        bundle = await export_bundle(session, scene.recruiter, interview.candidate_id, now=now)
        assert "device lost" in str(bundle)
    async with app_db.tenant(org) as session:
        await sweep(session, org, now=now + timedelta(days=29), blobs=Blobs())  # type: ignore[arg-type]
        assert (await session.scalars(select(ProblemReport))).all()
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        hold = await place(
            session,
            scene.recruiter,
            subject_type="candidate",
            subject_id=interview.candidate_id,
            reason="A dispute",
        )
        kept = await sweep(session, org, now=now + timedelta(days=31), blobs=Blobs())  # type: ignore[arg-type]
        assert kept.skipped_for_holds >= 1 and "problem_reports" not in kept.rows
        await release(session, scene.recruiter, hold.id, reason="Settled", now=now)
    async with app_db.tenant(org) as session:
        report = await sweep(session, org, now=now + timedelta(days=31), blobs=Blobs())  # type: ignore[arg-type]
        assert report.rows["problem_reports"] == 1
        assert not (await session.scalars(select(ProblemReport))).all()


async def test_the_technical_history_of_an_interview(
    app_db: Database, valkey: Redis, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    _, scene, clock, view = await under_way(app_db, valkey, make_hiring, org)
    at = clock.now()
    assert view.question is not None
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        candidate = await session.get_one(Candidate, interview.candidate_id)
        about = {"organization_id": org, "interview_id": interview.id}
        session.add_all(
            [
                SystemCheckResult(
                    **about,
                    app_version="1.4.0",
                    os="Windows 11",
                    results=[
                        {"check": "camera", "status": "pass", "detail": "Asha's webcam"},
                        {"check": "network", "status": "warn"},
                    ],
                    passed=True,
                    created_at=at + timedelta(seconds=30),
                ),
                AppCheck(
                    **about,
                    checked_at=at - timedelta(minutes=8),
                    outcome="outdated",
                    reasons=["old_version"],
                    app_version="1.4.0",
                    channel="stable",
                    arch="x64",
                ),
                Recording(
                    **about,
                    track="screen-1",
                    status="failed",
                    started_at=at,
                    attempts=3,
                    gaps=[
                        {
                            "from_seq": 4,
                            "to_seq": 6,
                            "from_time": (at + timedelta(minutes=1)).isoformat(),
                            "to_time": (at + timedelta(minutes=2)).isoformat(),
                            "reason": "missing",
                        }
                    ],
                ),
                RecordingSegment(
                    **about,
                    track="screen-1",
                    seq=1,
                    started_at=at,
                    duration_ms=5000,
                    bytes=10,
                    sha256="0" * 64,
                    container="mp4",
                    codec="h264",
                    blob_path="x",
                    attempts=4,
                ),
                ThirdEyePairing(
                    **about,
                    candidate_id=candidate.id,
                    token_hash=b"1" * 32,
                    status="disconnected",
                    expires_at=at + timedelta(hours=1),
                    connected_at=at,
                    disconnected_at=at + timedelta(minutes=3),
                    reconnects=2,
                ),
                *(
                    AiInvocation(
                        organization_id=org,
                        occurred_at=at + timedelta(seconds=n),
                        service="llm",
                        purpose="engine.analysis",
                        provider="mock",
                        model="mock",
                        input_refs={"interview_id": str(interview.id)},
                        output={"quality": "weak"},
                        latency_ms=100 * n,
                        cost_usd=Decimal(0),
                        status="error" if n == 3 else "ok",
                        error_code="timeout" if n == 3 else None,
                    )
                    for n in range(1, 5)
                ),
            ]
        )
    await send(app_db, scene, at + timedelta(minutes=4))
    async with app_db.tenant(org) as session:
        found = await diagnostics.of_interview(
            session, await session.get_one(Interview, scene.interview_id), now=at
        )
    seen = {(entry.area, entry.what): entry for entry in found.history}
    assert seen["checks", "passed"].details == {"warned": ["network"], "failed": []}
    assert seen["app", "outdated"].details["reasons"] == ["old_version"]
    assert seen["recording", "gap"].details == {"track": "screen-1", "reason": "missing"}
    assert seen["recording", "gap"].until == at + timedelta(minutes=2)
    assert seen["recording", "failed"].details["track"] == "screen-1"
    assert seen["phone", "disconnected"].at == at + timedelta(minutes=3)
    assert seen["ai", "failed"].details == {"purpose": "engine.analysis", "error": "timeout"}
    assert seen["report", "sent"].details == {"number": 1}
    assert ("interview", "started") in seen
    assert not {entry.area for entry in found.history} - set(diagnostics.AREAS)
    assert [entry.at for entry in found.history] == sorted(entry.at for entry in found.history)

    assert (found.app_version, found.os, found.client) == ("1.4.0", "Windows 11", "app")
    (screen,) = [track for track in found.tracks if track.track == "screen-1"]
    assert (screen.waiting, screen.most_attempts) == (1, 4)
    (calls,) = found.ai
    assert (calls.purpose, calls.calls, calls.failed) == ("engine.analysis", 4, 1)
    assert calls.slowest_ms == 400


async def test_the_file_for_support_names_nobody_and_judges_nobody(
    app_db: Database, valkey: Redis, make_hiring: Any, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    cond, scene, clock, view = await under_way(app_db, valkey, make_hiring, org)
    assert view.question is not None
    await cond.answer(
        org,
        scene.interview_id,
        view.question.id,
        "I would use a covering index here",
        by=CANDIDATE,
    )
    await send(app_db, scene, clock.now(), note="Call me, Asha")
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        candidate = await session.get_one(Candidate, interview.candidate_id)
        found = await diagnostics.of_interview(session, interview, now=clock.now())
        file = diagnostics.for_support(found)
    written = str(file)
    for kept_out in (
        candidate.name,
        str(candidate.id),
        str(candidate.email),
        "covering index",
        view.question.text,
        "Call me",
    ):
        assert kept_out not in written
    # The log was agreed to and shown, so it is in the file; that is what support needs.
    assert LOG in written
