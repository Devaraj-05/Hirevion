"""The technical history of one interview (SP-23, ADR-0174): what its equipment, its connection
and our services did, in the order it happened.

Everything comes from what is stored anyway, and only what is named here is shown. There is no
answer, no question, no score, no proctoring event and no adjustment in it: a new kind of history
entry stays out until somebody adds it to `HAPPENED`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import (
    AiInvocation,
    AppCheck,
    Interview,
    InterviewEvent,
    InterviewSession,
    ProblemReport,
    Recording,
    RecordingSegment,
    SystemCheckResult,
    ThirdEyePairing,
)
from hirevion_core.support.reports import of_interview as reports_of

AREAS = (
    "interview",
    "checks",
    "app",
    "agent",
    "recording",
    "phone",
    "ai",
    "help",
    "report",
)
# The interview's own history, by its action: the area and what happened.
HAPPENED: dict[str, tuple[str, str]] = {
    "invited": ("interview", "invited"),
    "rescheduled": ("interview", "rescheduled"),
    "started": ("interview", "started"),
    "interrupted": ("interview", "interrupted"),
    "resumed": ("interview", "resumed"),
    "completed": ("interview", "completed"),
    "abandoned": ("interview", "abandoned"),
    "expired": ("interview", "expired"),
    "cancelled": ("interview", "cancelled"),
    "browser_not_allowed": ("app", "browser_not_allowed"),
    "interview.no_sound": ("interview", "no_sound"),
    "question.no_sound": ("interview", "question_no_sound"),
    "agent.awaited": ("agent", "awaited"),
    "agent.redispatched": ("agent", "sent_again"),
    "third_eye_paired": ("phone", "code_shown"),
    "third_eye_redeemed": ("phone", "paired"),
    "third_eye_revoked": ("phone", "removed"),
    "help.requested": ("help", "requested"),
    "help.paused": ("help", "paused"),
    "help.resumed": ("help", "resumed"),
    "help.closed": ("help", "closed"),
}
EVENTS_MAX = 500
AI_FAILURES_MAX = 100
_CODE = re.compile(r"[a-z][a-z0-9_.-]{0,59}")
_OF_INTERVIEW = text(
    "COALESCE(ai_invocations.input_refs ->> 'interview_id', "
    "ai_invocations.input_refs ->> 'interview') = :interview"
)
_NAMES_ONE = text("ai_invocations.input_refs ?| ARRAY['interview_id', 'interview']")


@dataclass(frozen=True, slots=True)
class Entry:
    at: datetime
    area: str
    what: str
    details: dict[str, Any] = field(default_factory=dict)
    until: datetime | None = None


@dataclass(frozen=True, slots=True)
class Track:
    """How far a recording got: pieces of it that arrived, and that didn't yet."""

    track: str
    status: str | None
    arrived: int
    waiting: int
    most_attempts: int
    gaps: int


@dataclass(frozen=True, slots=True)
class AiCalls:
    purpose: str
    calls: int
    failed: int
    usual_ms: int
    slowest_ms: int


@dataclass(frozen=True, slots=True)
class Diagnostics:
    interview_id: UUID
    reference: str
    status: str
    made_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    client: str | None
    app_version: str | None
    os: str | None
    interruptions: int
    reconnects: int
    history: list[Entry]
    shortened: bool
    """There was more than is shown."""
    tracks: list[Track]
    ai: list[AiCalls]
    reports: list[ProblemReport]


def _code(value: object) -> str | None:
    """A reason of ours, never somebody's sentence."""
    return value if isinstance(value, str) and _CODE.fullmatch(value) else None


def _time(value: object) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) else None


async def of_interview(
    session: AsyncSession, interview: Interview, *, now: datetime
) -> Diagnostics:
    row = await session.get(InterviewSession, interview.id)
    checks = (
        await session.scalars(
            select(SystemCheckResult)
            .where(SystemCheckResult.interview_id == interview.id)
            .order_by(SystemCheckResult.created_at.desc())
            .limit(EVENTS_MAX)
        )
    ).all()
    reports = list(await reports_of(session, interview.id))
    happened, more = await _happened(session, interview.id)
    tracks, recorded = await _recordings(session, interview.id)
    ai, failed = await _ai(session, interview.id)
    history = [
        *happened,
        *(_checked(check) for check in checks),
        *await _app_checks(session, interview.id),
        *recorded,
        *await _phone(session, interview.id),
        *failed,
        *(Entry(one.created_at, "report", "sent", {"number": one.number}) for one in reports),
    ]
    # What the candidate's computer last said about itself.
    computer = checks[0] if checks else reports[0] if reports else None
    return Diagnostics(
        interview_id=interview.id,
        reference=reference(interview.number),
        status=interview.status,
        made_at=now,
        started_at=row.started_at if row else None,
        ended_at=row.ended_at if row else None,
        client=row.client if row else reports[0].client if reports else None,
        app_version=computer.app_version if computer else None,
        os=computer.os if computer else None,
        interruptions=row.interruptions if row else 0,
        reconnects=row.reconnects if row else 0,
        history=sorted(history, key=lambda entry: entry.at),
        shortened=more,
        tracks=tracks,
        ai=ai,
        reports=reports,
    )


async def _happened(session: AsyncSession, interview_id: UUID) -> tuple[list[Entry], bool]:
    rows = (
        await session.scalars(
            select(InterviewEvent)
            .where(
                InterviewEvent.interview_id == interview_id,
                InterviewEvent.action.in_(HAPPENED),
            )
            .order_by(InterviewEvent.created_at.desc(), InterviewEvent.id.desc())
            .limit(EVENTS_MAX + 1)
        )
    ).all()
    entries = []
    for row in rows[:EVENTS_MAX]:
        area, what = HAPPENED[row.action]
        details: dict[str, Any] = {}
        if reason := _code(row.reason):
            details["reason"] = reason
        if isinstance(seconds := row.details.get("paused_seconds"), int):
            details["seconds"] = seconds
        entries.append(Entry(row.created_at, area, what, details))
    return entries, len(rows) > EVENTS_MAX


def _checked(row: SystemCheckResult) -> Entry:
    def having(status: str) -> list[str]:
        names = (_code(one.get("check")) for one in row.results if one.get("status") == status)
        return [name for name in names if name]

    return Entry(
        row.created_at,
        "checks",
        "passed" if row.passed else "failed",
        {"warned": having("warn"), "failed": having("fail")},
    )


async def _app_checks(session: AsyncSession, interview_id: UUID) -> list[Entry]:
    rows = await session.scalars(
        select(AppCheck)
        .where(AppCheck.interview_id == interview_id)
        .order_by(AppCheck.checked_at.desc())
        .limit(EVENTS_MAX)
    )
    return [
        Entry(
            row.checked_at,
            "app",
            row.outcome,
            {
                "reasons": [reason for reason in row.reasons if _code(reason)],
                "version": row.app_version,
                "channel": row.channel,
                "arch": row.arch,
                "clock_seconds": row.clock_offset_seconds,
            },
        )
        for row in rows
    ]


async def _recordings(session: AsyncSession, interview_id: UUID) -> tuple[list[Track], list[Entry]]:
    arrived = RecordingSegment.state == "acknowledged"
    pieces: Mapping[str, Any] = {
        row.track: row
        for row in await session.execute(
            select(
                RecordingSegment.track,
                func.count(case((arrived, 1))).label("arrived"),
                func.count(case((~arrived, 1))).label("waiting"),
                func.max(RecordingSegment.attempts).label("attempts"),
            )
            .where(RecordingSegment.interview_id == interview_id)
            .group_by(RecordingSegment.track)
        )
    }
    recordings = {
        row.track: row
        for row in await session.scalars(
            select(Recording).where(Recording.interview_id == interview_id)
        )
    }
    entries = [entry for row in recordings.values() for entry in _recorded(row)]
    tracks = []
    for name in sorted({*pieces, *recordings}):
        piece, whole = pieces.get(name), recordings.get(name)
        tracks.append(
            Track(
                track=name,
                status=whole.status if whole else None,
                arrived=piece.arrived if piece else 0,
                waiting=piece.waiting if piece else 0,
                most_attempts=piece.attempts if piece else 0,
                gaps=len(whole.gaps) if whole else 0,
            )
        )
    return tracks, entries


def _recorded(row: Recording) -> list[Entry]:
    about = {"track": row.track}
    times = [
        (row.started_at, "started"),
        (row.stalled_since, "stalled"),
        (row.assembled_at, "assembled"),
        (row.updated_at if row.status == "failed" else None, "failed"),
    ]
    entries = [Entry(at, "recording", what, about) for at, what in times if at]
    for gap in row.gaps:
        if at := _time(gap.get("from_time")):
            details = {**about, "reason": _code(gap.get("reason"))}
            entries.append(Entry(at, "recording", "gap", details, _time(gap.get("to_time"))))
    return entries


async def _phone(session: AsyncSession, interview_id: UUID) -> list[Entry]:
    rows = await session.scalars(
        select(ThirdEyePairing)
        .where(ThirdEyePairing.interview_id == interview_id)
        .order_by(ThirdEyePairing.created_at.desc())
        .limit(EVENTS_MAX)
    )
    return [
        Entry(at, "phone", what, {"reconnects": row.reconnects})
        for row in rows
        for at, what in ((row.connected_at, "connected"), (row.disconnected_at, "disconnected"))
        if at
    ]


async def _ai(session: AsyncSession, interview_id: UUID) -> tuple[list[AiCalls], list[Entry]]:
    of_it = (_NAMES_ONE, _OF_INTERVIEW.bindparams(interview=str(interview_id)))
    failed = AiInvocation.status == "error"
    summary = await session.execute(
        select(
            AiInvocation.purpose,
            func.count().label("calls"),
            func.count(case((failed, 1))).label("failed"),
            func.percentile_cont(0.5).within_group(AiInvocation.latency_ms).label("usual"),
            func.max(AiInvocation.latency_ms).label("slowest"),
        )
        .where(*of_it)
        .group_by(AiInvocation.purpose)
        .order_by(AiInvocation.purpose)
    )
    calls = [
        AiCalls(row.purpose, row.calls, row.failed, round(row.usual), row.slowest)
        for row in summary
    ]
    failures = await session.execute(
        select(AiInvocation.occurred_at, AiInvocation.purpose, AiInvocation.error_code)
        .where(*of_it, failed)
        .order_by(AiInvocation.occurred_at.desc())
        .limit(AI_FAILURES_MAX)
    )
    return calls, [
        Entry(
            row.occurred_at,
            "ai",
            "failed",
            {"purpose": row.purpose, "error": _code(row.error_code)},
        )
        for row in failures
    ]


def for_support(found: Diagnostics) -> dict[str, Any]:
    """What the organisation can send to Hirevion's support: the same, without who it was about
    or what they wrote. The logs are in it; the candidate saw them and agreed."""
    data = asdict(replace(found, reports=[]))
    del data["interview_id"]
    data["reports"] = [
        {
            "number": report.number,
            "sent_at": report.created_at,
            "client": report.client,
            "app_version": report.app_version,
            "os": report.os,
            "has_note": bool(report.note),
            "shortened": report.shortened,
            "log": report.log,
        }
        for report in found.reports
    ]
    return data
