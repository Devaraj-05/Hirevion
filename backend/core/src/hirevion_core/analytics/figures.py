"""The analytics page's figures (SP-21; PRD §73, §74, §106), counted from the data within the
reader's scope and under the dashboard's seven filters (`hirevion_core.dashboard`). Definitions
are in `catalogue.py`; every figure here is computed exactly as it says there.

Applications are those `dashboard.applications_in` keeps, interviews those `interviews_in` keeps,
so a number never counts what the reader couldn't open. Platform KPIs about AI calls and
background jobs cover the organisation in the date window (they belong to no single job). With
no date filter the window is the last 30 days, for those and for the daily roll-ups.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeGuard
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    cast,
    exists,
    false,
    func,
    literal_column,
    or_,
    select,
    tuple_,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Date

from hirevion_core.access.errors import Invalid
from hirevion_core.access.scope import ResourceScope
from hirevion_core.analytics.catalogue import ELSEWHERE, FUNNEL, KPIS
from hirevion_core.dashboard import DashboardFilters, applications_in, interviews_in
from hirevion_core.evaluation.points import slot_points
from hirevion_core.hiring.workflow import FINISHED
from hirevion_core.models import (
    AiInvocation,
    ApplicationHistory,
    ApplicationStatusHistory,
    Candidate,
    Consent,
    Document,
    Evaluation,
    Interview,
    InterviewQuestion,
    InterviewSession,
    Job,
    JobSkill,
    ProctorEvent,
    ProctorEventReview,
    Recording,
    RecordingSegment,
    ScreeningResult,
    SystemCheckResult,
    ThirdEyePairing,
    User,
)
from hirevion_core.proctoring import gaze
from hirevion_core.proctoring.catalogue import RECORDS
from hirevion_core.proctoring.rules import PHONE, POSSIBLE_PHONE_KIND

SHORTLIST_OR_LATER = (
    "shortlisted",
    "interview_invited",
    "interview_started",
    "interview_completed",
    "additional_review",
    "selected",
)
REVIEW_OR_DECIDED = ("interview_completed", "additional_review", "selected", "rejected", "on_hold")
OUTCOMES = ("selected", "rejected", "on_hold")
LIVE_PURPOSES = ("interview.analyze", "interview.follow_up")
DOCUMENT_JOBS_OK, DOCUMENT_JOBS_FAILED = ("parsed",), ("failed",)
DEFAULT_WINDOW_DAYS = 30
# One daily row per day: a longer range would make an endless chart and response (review).
MAX_WINDOW_DAYS = 366
DEFAULT_BASELINE_MINUTES = 6
MIN_GROUP = 5
FOUR_FIFTHS = 0.8
TOP_JOBS = 20
TOP_EVENTS = 10
COVERAGE_LIMIT = 500


def _number(value: Any) -> TypeGuard[int | float]:
    """A real score: JSON's true and false are not numbers here (review)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _rate(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def _round(value: Any, places: int = 1) -> float | None:
    return None if value is None else round(float(value), places)


def _hours(seconds: Any) -> float | None:
    return None if seconds is None else _round(seconds / 3600)


def _seconds(later: Any, earlier: Any) -> Any:
    return func.extract("epoch", later - earlier)


def _median(expr: Any) -> Any:
    return func.percentile_cont(0.5).within_group(expr)


@dataclass(frozen=True, slots=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def of(cls, filters: DashboardFilters, now: datetime) -> Window:
        end = filters.date_to or now
        start = filters.date_from or end - timedelta(days=DEFAULT_WINDOW_DAYS)
        return cls(start, end)

    def days(self) -> list[date]:
        # The end is exclusive: a range to midnight doesn't end on an empty day (review).
        first = self.start.astimezone(UTC).date()
        last = (self.end - timedelta(microseconds=1)).astimezone(UTC).date()
        return [first + timedelta(days=n) for n in range((last - first).days + 1)]


@dataclass
class Analytics:
    window: Window
    funnel: list[dict[str, Any]] = field(default_factory=list)
    outcomes: dict[str, int] = field(default_factory=dict)
    rates: dict[str, float | None] = field(default_factory=dict)
    jobs: list[dict[str, Any]] = field(default_factory=list)
    duration: dict[str, Any] = field(default_factory=dict)
    times: dict[str, float | None] = field(default_factory=dict)
    skills: list[dict[str, Any]] = field(default_factory=list)
    coding: dict[str, Any] = field(default_factory=dict)
    proctoring: dict[str, Any] = field(default_factory=dict)
    recruiters: list[dict[str, Any]] = field(default_factory=list)
    daily: list[dict[str, Any]] = field(default_factory=list)
    drop_off: list[dict[str, Any]] = field(default_factory=list)
    kpis: list[dict[str, Any]] = field(default_factory=list)
    adverse_impact: list[dict[str, Any]] = field(default_factory=list)
    withheld: list[str] = field(default_factory=list)
    """Sections the reader may not see (`candidates`, `proctoring`): left empty."""


def _with_history(apps: Any) -> Any:
    """The applications with what happened to each: gathered once for all of them and joined,
    instead of looked up for one application after the other (ADR-0137)."""
    ids = select(apps.c.id)
    moved = (
        select(
            ApplicationStatusHistory.application_id,
            func.min(ApplicationStatusHistory.created_at).label("first"),
        )
        .where(
            ApplicationStatusHistory.to_status.in_(SHORTLIST_OR_LATER),
            ApplicationStatusHistory.application_id.in_(ids),
        )
        .group_by(ApplicationStatusHistory.application_id)
        .subquery()
    )
    held = (
        select(
            Interview.application_id,
            func.min(Interview.started_at).label("started"),
            func.bool_or(Interview.invited_at.is_not(None)).label("invited"),
            func.bool_or(Interview.status.in_(FINISHED)).label("finished"),
        )
        .where(Interview.application_id.in_(ids))
        .group_by(Interview.application_id)
        .subquery()
    )
    screened = (
        select(ScreeningResult.application_id, func.min(ScreeningResult.created_at).label("first"))
        .where(ScreeningResult.application_id.in_(ids))
        .group_by(ScreeningResult.application_id)
        .subquery()
    )
    return (
        select(
            apps.c.created_at,
            apps.c.hiring_status,
            apps.c.source,
            func.coalesce(func.nullif(func.trim(Candidate.location), ""), "Not stated").label(
                "location"
            ),
            apps.c.screening_result_id.is_not(None).label("screened"),
            (Document.status == "parsed").label("resume_read"),
            or_(
                apps.c.hiring_status.in_(SHORTLIST_OR_LATER),
                moved.c.first.is_not(None),
                held.c.application_id.is_not(None),
            ).label("shortlisted"),
            moved.c.first.label("shortlisted_at"),
            held.c.started.label("started_at"),
            held.c.invited.label("invited"),
            held.c.finished.label("finished"),
            screened.c.first.label("screened_at"),
        )
        .select_from(apps)
        .join(Candidate, Candidate.id == apps.c.candidate_id)
        .outerjoin(Document, Document.id == apps.c.document_id)
        .outerjoin(moved, moved.c.application_id == apps.c.id)
        .outerjoin(held, held.c.application_id == apps.c.id)
        .outerjoin(screened, screened.c.application_id == apps.c.id)
        .subquery()
    )


TOTAL, BY_SOURCE, BY_LOCATION = 3, 1, 2
"""What `grouping(source, location)` gives: a bit for each that the row isn't grouped by."""


async def _applications(session: AsyncSession, apps: Any, result: Analytics) -> None:
    """The funnel, the times and the four-fifths comparison, from one reading of the data: the
    totals, and the same by source and by place."""
    told = _with_history(apps)
    finished = told.c.finished
    reviewed = and_(finished, told.c.hiring_status.in_(REVIEW_OR_DECIDED))
    decided = and_(finished, told.c.hiring_status.in_(OUTCOMES))
    counted = [
        func.count(),
        func.count().filter(told.c.resume_read),
        func.count().filter(told.c.screened),
        func.count().filter(told.c.shortlisted),
        func.count().filter(told.c.invited),
        func.count().filter(told.c.started_at.is_not(None)),
        func.count().filter(finished),
        func.count().filter(reviewed),
        func.count().filter(decided),
        *(func.count().filter(and_(finished, told.c.hiring_status == o)) for o in OUTCOMES),
    ]
    grouped = func.grouping(told.c.source, told.c.location)
    rows = (
        await session.execute(
            select(
                grouped,
                told.c.source,
                told.c.location,
                # Of the screened only: a candidate sent straight to an interview isn't one of
                # them (review).
                func.count().filter(and_(told.c.screened, told.c.shortlisted)),
                _median(_seconds(told.c.shortlisted_at, told.c.created_at)),
                _median(_seconds(told.c.started_at, told.c.created_at)),
                _median(_seconds(told.c.screened_at, told.c.created_at)),
                *counted,
            )
            .select_from(told)
            .group_by(func.grouping_sets(tuple_(), tuple_(told.c.source), tuple_(told.c.location)))
        )
    ).all()
    total = next(row for row in rows if row[0] == TOTAL)  # there is one also without applications
    _, _, _, screened_shortlisted, to_shortlist, to_interview, to_screening, *counts = total
    counts = [int(value) for value in counts]
    result.funnel = [
        {"stage": key, "count": count} for (key, _), count in zip(FUNNEL, counts, strict=False)
    ]
    result.outcomes = dict(zip(OUTCOMES, counts[len(FUNNEL) :], strict=True))
    everyone, _, screened, shortlisted = counts[:4]
    result.rates["screening_conversion"] = _rate(screened, everyone)
    result.rates["shortlist_rate"] = _rate(int(screened_shortlisted), screened)
    result.rates["shortlist_conversion"] = _rate(shortlisted, everyone)
    result.times["time_to_shortlist"] = _hours(to_shortlist)
    result.times["time_to_interview"] = _hours(to_interview)
    result.times["resume_screening_time"] = _round(to_screening)
    result.adverse_impact = [
        *_adverse_impact("source", [(r[1], r[9], r[3]) for r in rows if r[0] == BY_SOURCE]),
        *_adverse_impact("location", [(r[2], r[9], r[3]) for r in rows if r[0] == BY_LOCATION]),
    ]


def _adverse_impact(
    dimension: str, counted: Sequence[tuple[Any, Any, Any]]
) -> list[dict[str, Any]]:
    """The four-fifths comparison of (group, screened, shortlisted of them)."""
    rows = [(str(group), int(n), int(advanced)) for group, n, advanced in counted if n > 0]
    best = max((a / n for _, n, a in rows if n >= MIN_GROUP), default=0.0)
    groups = []
    for group, n, advanced in sorted(rows, key=lambda item: (-item[1], item[0])):
        rate = advanced / n
        ratio = round(rate / best, 4) if best and n >= MIN_GROUP else None
        groups.append(
            {
                "dimension": dimension,
                "group": group,
                "screened": n,
                "shortlisted": advanced,
                "selection_rate": round(rate, 4),
                "impact_ratio": ratio,
                "flagged": ratio is not None and ratio < FOUR_FIFTHS,
            }
        )
    return groups


async def _jobs(session: AsyncSession, apps: Any, result: Analytics) -> None:
    rows = await session.execute(
        select(Job.id, Job.number, Job.title, func.count())
        .select_from(apps)
        .join(Job, Job.id == apps.c.job_id)
        .group_by(Job.id, Job.number, Job.title)
        .order_by(func.count().desc(), Job.number)
        .limit(TOP_JOBS)
    )
    result.jobs = [
        {"job_id": str(job_id), "number": number, "title": title, "applications": int(count)}
        for job_id, number, title, count in rows
    ]


async def _jd_to_shortlist(session: AsyncSession, apps: Any) -> float | None:
    per_job = (
        select(
            apps.c.job_id.label("job_id"),
            func.min(ApplicationStatusHistory.created_at).label("first"),
        )
        .select_from(apps)
        .join(ApplicationStatusHistory, ApplicationStatusHistory.application_id == apps.c.id)
        .where(ApplicationStatusHistory.to_status.in_(SHORTLIST_OR_LATER))
        .group_by(apps.c.job_id)
        .subquery()
    )
    value = await session.scalar(
        select(_median(_seconds(per_job.c.first, Job.created_at)))
        .select_from(per_job)
        .join(Job, Job.id == per_job.c.job_id)
    )
    return _round(value / 3600) if value is not None else None


async def _screening_quality(session: AsyncSession, apps: Any) -> dict[str, float | None]:
    row = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(ApplicationHistory.override.is_(True)),
            )
            .select_from(apps)
            .join(ApplicationHistory, ApplicationHistory.application_id == apps.c.id)
            .where(ApplicationHistory.action.in_(("shortlist", "reject")))
        )
    ).one()
    actions, overrides = int(row[0]), int(row[1])
    agreement = _rate(actions - overrides, actions)
    # Each interview's own evaluation, never a repeated one (ADR-0107). One without an overall
    # score (too little was assessed) is counted apart, never as 0.
    latest = (
        select(Evaluation.interview_id, Evaluation.overall_score, Evaluation.withheld_reason)
        .where(Evaluation.status == "ready", Evaluation.kind == "initial")
        .order_by(Evaluation.interview_id, Evaluation.sequence.desc())
        .distinct(Evaluation.interview_id)
        .subquery()
    )
    shortlisted_score, not_scored = (
        await session.execute(
            select(
                func.avg(latest.c.overall_score),
                func.count().filter(latest.c.withheld_reason.is_not(None)),
            )
            .select_from(apps)
            .join(Interview, Interview.application_id == apps.c.id)
            .join(latest, latest.c.interview_id == Interview.id)
        )
    ).one()
    return {
        "agreement": agreement,
        "override_rate": _rate(overrides, actions),
        "shortlisted_interview_score": _round(shortlisted_score, 2),
        "shortlisted_not_enough_to_score": int(not_scored),
    }


async def _interviews(
    session: AsyncSession, ivs: Any, result: Analytics
) -> dict[str, float | None]:
    finished = ivs.c.status.in_(FINISHED)
    minutes = _seconds(ivs.c.ended_at, ivs.c.started_at) / 60
    row = (
        await session.execute(
            select(
                func.count().filter(ivs.c.started_at.is_not(None)),
                func.count().filter(finished),
                func.count().filter(finished, ivs.c.ended_at.is_not(None)),
                _median(minutes).filter(finished, ivs.c.ended_at.is_not(None)),
                func.avg(minutes).filter(finished, ivs.c.ended_at.is_not(None)),
            ).select_from(ivs)
        )
    ).one()
    started, finished_n = int(row[0]), int(row[1])
    result.rates["interview_completion"] = _rate(finished_n, started)
    result.duration = {
        "interviews": int(row[2]),
        "median_minutes": _round(row[3]),
        "mean_minutes": _round(row[4]),
    }
    # Each finished interview's own evaluation, never a repeated one.
    latest = (
        select(Evaluation)
        .where(Evaluation.interview_id.in_(select(ivs.c.id).where(finished)))
        .where(Evaluation.status == "ready", Evaluation.kind == "initial")
        .order_by(Evaluation.interview_id, Evaluation.sequence.desc())
        .distinct(Evaluation.interview_id)
    )
    evaluations = list((await session.scalars(latest)).all())
    by_skill: dict[str, list[float]] = defaultdict(list)
    names: dict[str, str] = {}
    coding: list[float] = []
    points: list[float] = []
    asked = 0
    for evaluation in evaluations:
        for entry in evaluation.skills or []:
            skill, score = entry.get("skill"), entry.get("score")
            if _number(score) and isinstance(skill, str):
                key = skill.strip().lower()
                names.setdefault(key, skill.strip())
                by_skill[key].append(float(score))
        slot = (evaluation.summary or {}).get("coding") or {}
        if slot.get("status") not in (None, "not_asked"):
            asked += 1
            if _number(slot.get("score")):
                coding.append(float(slot["score"]))
            if (total := slot_points(slot)) is not None:
                points.append(total)
    result.skills = sorted(
        (
            {
                "skill": names[key],
                "average": round(sum(scores) / len(scores), 2),
                "interviews": len(scores),
            }
            for key, scores in by_skill.items()
        ),
        key=lambda item: (-item["interviews"], item["skill"].lower()),
    )
    result.coding = {
        "evaluated": len(evaluations),
        "asked": asked,
        "average": round(sum(coding) / len(coding), 2) if coding else None,
        "average_points": round(sum(points) / len(points), 1) if points else None,
    }
    return {"interview_completion": result.rates["interview_completion"]}


def _event_name() -> ColumnElement[str]:
    """For a query of events: their name, with the possible phones apart from the phones."""
    sure = func.coalesce(
        ProctorEvent.details[("sure",)].astext, ProctorEvent.details[("third_eye", "sure")].astext
    )
    return case(
        (and_(ProctorEvent.event == PHONE, sure == "false"), POSSIBLE_PHONE_KIND),
        else_=ProctorEvent.event,
    )


async def _proctoring(session: AsyncSession, ivs: Any, result: Analytics) -> None:
    in_scope = ProctorEvent.interview_id.in_(select(ivs.c.id))
    severities = {
        str(severity): int(count)
        for severity, count in await session.execute(
            select(ProctorEvent.severity, func.count())
            .where(in_scope, gaze.counts())
            .group_by(ProctorEvent.severity)
        )
    }
    kind = _event_name()
    kinds = [
        {"event": str(event), "count": int(count)}
        for event, count in await session.execute(
            select(kind, func.count())
            .where(in_scope, ProctorEvent.event.not_in(RECORDS), gaze.counts())
            .group_by(kind)
            .order_by(func.count().desc(), kind)
            .limit(TOP_EVENTS)
        )
    ]
    outcomes = {
        str(outcome): int(count)
        for outcome, count in await session.execute(
            select(ProctorEvent.review_status, func.count())
            .where(in_scope, ProctorEvent.review_status != "pending")
            .group_by(ProctorEvent.review_status)
        )
    }
    result.proctoring = {
        "by_severity": {s: severities.get(s, 0) for s in ("INFO", "WARNING", "CRITICAL")},
        "by_event": kinds,
        "reviews": outcomes,
    }


async def _recruiters(session: AsyncSession, apps: Any, ivs: Any, result: Analytics) -> None:
    people: dict[UUID, dict[str, int]] = defaultdict(
        lambda: {"status_changes": 0, "decisions": 0, "interviews_scheduled": 0, "reviews": 0}
    )
    for actor, changes, decisions in await session.execute(
        select(
            ApplicationStatusHistory.actor_id,
            func.count(),
            func.count().filter(ApplicationStatusHistory.decision.is_(True)),
        )
        .where(
            ApplicationStatusHistory.application_id.in_(select(apps.c.id)),
            ApplicationStatusHistory.actor_id.is_not(None),
        )
        .group_by(ApplicationStatusHistory.actor_id)
    ):
        if actor is None:
            continue
        people[actor]["status_changes"] += int(changes)
        people[actor]["decisions"] += int(decisions)
    for creator, count in await session.execute(
        select(ivs.c.created_by, func.count())
        .where(ivs.c.created_by.is_not(None))
        .group_by(ivs.c.created_by)
    ):
        people[creator]["interviews_scheduled"] += int(count)
    for reviewer, count in await session.execute(
        select(ProctorEventReview.reviewer_id, func.count())
        .where(ProctorEventReview.interview_id.in_(select(ivs.c.id)))
        .group_by(ProctorEventReview.reviewer_id)
    ):
        people[reviewer]["reviews"] += int(count)
    names = dict(
        (await session.execute(select(User.id, User.name).where(User.id.in_(list(people))))).all()
    )
    result.recruiters = sorted(
        (
            {"user_id": str(uid), "name": names.get(uid, ""), **counts}
            for uid, counts in people.items()
        ),
        key=lambda item: (-sum(v for k, v in item.items() if isinstance(v, int)), item["name"]),
    )


async def _daily(session: AsyncSession, apps: Any, ivs: Any, result: Analytics) -> None:
    window = result.window
    days = {
        day.isoformat(): {"applications": 0, "screened": 0, "completed": 0} for day in window.days()
    }

    def day_of(column: Any) -> Any:
        # A label, grouped by name: the SELECT and the GROUP BY would otherwise bind 'UTC' as two
        # parameters, and PostgreSQL would take them for two expressions.
        return cast(func.timezone(literal_column("'UTC'"), column), Date).label("day")

    for day, count in await session.execute(
        select(day_of(apps.c.created_at), func.count())
        .where(apps.c.created_at >= window.start, apps.c.created_at < window.end)
        .group_by(literal_column("day"))
    ):
        if day.isoformat() in days:
            days[day.isoformat()]["applications"] = int(count)
    for day, count in await session.execute(
        select(day_of(ScreeningResult.created_at), func.count())
        .where(
            ScreeningResult.application_id.in_(select(apps.c.id)),
            ScreeningResult.created_at >= window.start,
            ScreeningResult.created_at < window.end,
        )
        .group_by(literal_column("day"))
    ):
        if day.isoformat() in days:
            days[day.isoformat()]["screened"] = int(count)
    for day, count in await session.execute(
        select(day_of(ivs.c.completed_at), func.count())
        .where(ivs.c.completed_at >= window.start, ivs.c.completed_at < window.end)
        .group_by(literal_column("day"))
    ):
        if day.isoformat() in days:
            days[day.isoformat()]["completed"] = int(count)
    result.daily = [{"day": day, **counts} for day, counts in days.items()]


async def _drop_off(session: AsyncSession, ivs: Any, result: Analytics) -> float | None:
    invited = ivs.c.invited_at.is_not(None)
    checked = exists(select(SystemCheckResult.id).where(SystemCheckResult.interview_id == ivs.c.id))
    consented = exists(select(Consent.id).where(Consent.interview_id == ivs.c.id))
    row = (
        await session.execute(
            select(
                func.count().filter(invited),
                func.count().filter(invited, checked),
                func.count().filter(invited, consented),
                func.count().filter(invited, ivs.c.started_at.is_not(None)),
                func.count().filter(invited, ivs.c.status.in_(FINISHED)),
            ).select_from(ivs)
        )
    ).one()
    steps = ("invited", "system_check", "consent", "started", "finished")
    counts = [int(value) for value in row]
    result.drop_off = [
        {"step": step, "count": count, "share": _rate(count, counts[0])}
        for step, count in zip(steps, counts, strict=True)
    ]
    return _rate(counts[0] - counts[3], counts[0])


async def _ai_latency(session: AsyncSession, window: Window) -> float | None:
    value = await session.scalar(
        select(func.percentile_cont(0.95).within_group(AiInvocation.latency_ms)).where(
            AiInvocation.purpose.in_(LIVE_PURPOSES),
            AiInvocation.occurred_at >= window.start,
            AiInvocation.occurred_at < window.end,
        )
    )
    return _round(value, 0)


async def _skill_coverage(session: AsyncSession, ivs: Any) -> float | None:
    finished = list(
        (
            await session.execute(
                select(ivs.c.id, ivs.c.job_id)
                .where(ivs.c.status.in_(FINISHED))
                .order_by(ivs.c.completed_at.desc().nulls_last(), ivs.c.id)
                .limit(COVERAGE_LIMIT)
            )
        ).all()
    )
    if not finished:
        return None
    required: dict[UUID, set[str]] = defaultdict(set)
    for job_id, name in await session.execute(
        select(JobSkill.job_id, JobSkill.name).where(
            JobSkill.job_id.in_({job for _, job in finished}), JobSkill.importance == "required"
        )
    ):
        required[job_id].add(name.strip().lower())
    asked: dict[UUID, set[str]] = defaultdict(set)
    for interview_id, skill in await session.execute(
        select(InterviewQuestion.interview_id, InterviewQuestion.skill).where(
            InterviewQuestion.interview_id.in_([iv for iv, _ in finished]),
            InterviewQuestion.skill.is_not(None),
        )
    ):
        asked[interview_id].add(str(skill).strip().lower())
    shares = [
        len(required[job] & asked[iv]) / len(required[job]) for iv, job in finished if required[job]
    ]
    return round(sum(shares) / len(shares), 4) if shares else None


async def _proctoring_kpis(session: AsyncSession, ivs: Any) -> dict[str, float | None]:
    in_scope = select(ivs.c.id)
    latency = await session.scalar(
        select(_median(_seconds(ProctorEvent.received_at, ProctorEvent.started_at))).where(
            ProctorEvent.interview_id.in_(in_scope), ProctorEvent.severity == "CRITICAL"
        )
    )
    reviewed = (
        await session.execute(
            select(
                func.count(), func.count().filter(ProctorEvent.review_status == "false_positive")
            ).where(
                ProctorEvent.interview_id.in_(in_scope), ProctorEvent.review_status != "pending"
            )
        )
    ).one()
    with_recordings = (
        select(Recording.interview_id)
        .where(Recording.interview_id.in_(select(ivs.c.id).where(ivs.c.status.in_(FINISHED))))
        .group_by(Recording.interview_id)
        .subquery()
    )
    playable = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(
                    ~exists(
                        select(Recording.id).where(
                            Recording.interview_id == with_recordings.c.interview_id,
                            Recording.status != "assembled",
                        )
                    )
                ),
            ).select_from(with_recordings)
        )
    ).one()
    connected = (
        select(ThirdEyePairing.interview_id)
        .where(
            ThirdEyePairing.interview_id.in_(in_scope), ThirdEyePairing.connected_at.is_not(None)
        )
        .group_by(ThirdEyePairing.interview_id)
        .subquery()
    )
    stayed = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(
                    ~exists(
                        select(ProctorEvent.id).where(
                            ProctorEvent.interview_id == connected.c.interview_id,
                            ProctorEvent.event == "THIRD_EYE_DISCONNECTED",
                            ProctorEvent.severity != "INFO",
                        )
                    )
                ),
            ).select_from(connected)
        )
    ).one()
    return {
        "detection_latency": _round(latency),
        "false_positive_rate": _rate(int(reviewed[1]), int(reviewed[0])),
        "recording_availability": _rate(int(playable[1]), int(playable[0])),
        "third_eye_reliability": _rate(int(stayed[1]), int(stayed[0])),
    }


async def _platform_kpis(
    session: AsyncSession, ivs: Any, window: Window
) -> dict[str, float | None]:
    in_scope = select(ivs.c.id)
    segments = (
        await session.execute(
            select(
                func.count(), func.count().filter(RecordingSegment.acknowledged_at.is_not(None))
            ).where(RecordingSegment.interview_id.in_(in_scope))
        )
    ).one()
    sessions = (
        await session.execute(
            select(func.count(), func.count().filter(InterviewSession.interruptions == 0)).where(
                InterviewSession.interview_id.in_(in_scope)
            )
        )
    ).one()
    documents = (
        await session.execute(
            select(
                func.count().filter(Document.status.in_(DOCUMENT_JOBS_OK)),
                func.count().filter(Document.status.in_(DOCUMENT_JOBS_FAILED)),
            ).where(Document.created_at >= window.start, Document.created_at < window.end)
        )
    ).one()
    evaluations = (
        await session.execute(
            select(
                func.count().filter(Evaluation.status == "ready"),
                func.count().filter(Evaluation.status == "failed"),
            ).where(Evaluation.created_at >= window.start, Evaluation.created_at < window.end)
        )
    ).one()
    ok = int(documents[0]) + int(evaluations[0])
    failed = int(documents[1]) + int(evaluations[1])
    report_time = await session.scalar(
        select(_median(_seconds(Evaluation.completed_at, Interview.completed_at)))
        .join(Interview, Interview.id == Evaluation.interview_id)
        .where(
            Evaluation.interview_id.in_(in_scope),
            Evaluation.status == "ready",
            Evaluation.sequence == 1,
            Evaluation.completed_at.is_not(None),
            Interview.completed_at.is_not(None),
        )
    )
    return {
        "upload_success": _rate(int(segments[1]), int(segments[0])),
        "webrtc_reliability": _rate(int(sessions[1]), int(sessions[0])),
        "worker_success": _rate(ok, ok + failed),
        "report_generation_time": _round(report_time),
    }


async def analytics(
    session: AsyncSession,
    scope: ResourceScope,
    filters: DashboardFilters,
    *,
    now: datetime,
    baseline_minutes: int = DEFAULT_BASELINE_MINUTES,
    reviewer_only: UUID | None = None,
    candidates: bool = True,
    proctoring: bool = True,
) -> Analytics:
    """The figures, read as the dashboard reads them (review, 2026-12-01): someone who only
    reviews sees only their interviews; without `candidates` the application figures, and
    without `proctoring` the proctoring ones, are withheld (left empty and listed)."""
    window = Window.of(filters, now)
    if window.end - window.start > timedelta(days=MAX_WINDOW_DAYS):
        raise Invalid(
            "window-too-long",
            f"Choose a period of at most {MAX_WINDOW_DAYS} days",
            field="from",
        )
    if filters.date_to is not None and filters.date_from is None:
        # Only an end date: every figure covers the same period as the daily chart.
        filters = replace(filters, date_from=window.start)
    result = Analytics(window=window)
    applications = applications_in(scope, filters)
    if not candidates:
        applications = applications.where(false())
        result.withheld.append("candidates")
    if not proctoring:
        result.withheld.append("proctoring")
    apps = applications.subquery()
    ivs = interviews_in(scope, filters, reviewer_only).subquery()
    await _applications(session, apps, result)
    await _jobs(session, apps, result)
    await _interviews(session, ivs, result)
    if proctoring:
        await _proctoring(session, ivs, result)
    else:
        result.proctoring = {"by_severity": {}, "by_event": [], "reviews": {}}
    await _recruiters(session, apps, ivs, result)
    await _daily(session, apps, ivs, result)
    drop_off = await _drop_off(session, ivs, result)
    quality = await _screening_quality(session, apps)
    screened = next((s["count"] for s in result.funnel if s["stage"] == "screened"), 0)
    values: dict[str, float | None] = {
        "time_jd_to_shortlist": await _jd_to_shortlist(session, apps),
        "resume_screening_time": result.times.pop("resume_screening_time", None),
        "screening_quality": quality["agreement"],
        "recruiter_time_saved": round(screened * baseline_minutes / 60, 1),
        "shortlist_conversion": result.rates.get("shortlist_conversion"),
        "interview_completion": result.rates.get("interview_completion"),
        "candidate_drop_off": drop_off,
        "ai_response_latency": await _ai_latency(session, result.window),
        "interview_duration": result.duration.get("median_minutes"),
        "skill_coverage": await _skill_coverage(session, ivs),
        **(await _proctoring_kpis(session, ivs) if proctoring else {}),
        **await _platform_kpis(session, ivs, result.window),
    }
    extras: dict[str, dict[str, Any]] = {
        "screening_quality": {
            "override_rate": quality["override_rate"],
            "shortlisted_interview_score": quality["shortlisted_interview_score"],
            "shortlisted_not_enough_to_score": quality["shortlisted_not_enough_to_score"],
        },
        "recruiter_time_saved": {"baseline_minutes": baseline_minutes, "screened": screened},
        "interview_duration": {"mean_minutes": result.duration.get("mean_minutes")},
    }
    result.kpis = [
        {
            "key": metric.key,
            "group": metric.group,
            "unit": metric.unit,
            "value": None if metric.key in ELSEWHERE else values.get(metric.key),
            "measured_in": ELSEWHERE.get(metric.key),
            "details": extras.get(metric.key, {}),
        }
        for metric in KPIS
    ]
    return result


def scored(value: float | None, unit: str) -> str:
    """A KPI's value as plain text for the CSV export."""
    if value is None:
        return ""
    if unit == "rate":
        return f"{value:.4f}"
    return f"{value:g}"


__all__ = ["Analytics", "Window", "analytics", "scored"]
