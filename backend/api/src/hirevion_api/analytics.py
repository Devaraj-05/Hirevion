"""Recruitment analytics and product KPIs (SP-21; PRD §73, §74, §106): the analytics page's
figures under the dashboard's seven filters, and each table as CSV. Definitions:
`hirevion_core.analytics.catalogue` and `docs/analytics/metrics.md`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.csv_export import csv_response
from hirevion_api.deps import get_redis
from hirevion_api.interviews.assigned_schemas import InterviewStatus
from hirevion_api.problems import ProblemError
from hirevion_api.review.schemas import HiringStatus
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.scope import ResourceScope, resource_scope
from hirevion_core.analytics import cache
from hirevion_core.analytics.catalogue import (
    ADVERSE_IMPACT,
    ANALYTICS,
    FUNNEL,
    KPIS,
    SCORE_RESULTS,
    SCORE_VALIDITY,
)
from hirevion_core.analytics.figures import Analytics, analytics, scored
from hirevion_core.analytics.validity import Validity, score_validity
from hirevion_core.dashboard import DashboardFilters

router = api_router(tags=["analytics"])

ViewsAnalytics = Annotated[Principal, requires("reports.analytics.view")]
Table = Literal["funnel", "jobs", "skills", "recruiters", "proctoring", "daily", "kpis", "impact"]


class Definition(BaseModel):
    key: str
    group: str
    unit: str
    definition: str


class Stage(BaseModel):
    stage: str
    count: int


class JobApplications(BaseModel):
    job_id: UUID
    number: int
    title: str
    applications: int


class SkillAverage(BaseModel):
    skill: str
    average: float
    interviews: int


class EventCount(BaseModel):
    event: str
    count: int


class Proctoring(BaseModel):
    by_severity: dict[str, int]
    by_event: list[EventCount]
    reviews: dict[str, int]


class RecruiterActivity(BaseModel):
    user_id: UUID
    name: str
    status_changes: int
    decisions: int
    interviews_scheduled: int
    reviews: int


class Day(BaseModel):
    day: str
    applications: int
    screened: int
    completed: int


class DropOffStep(BaseModel):
    step: str
    count: int
    share: float | None


class Kpi(BaseModel):
    key: str
    group: str
    unit: str
    value: float | None
    measured_in: str | None
    """Where a KPI the database can't measure is measured instead; `value` is then null."""
    details: dict[str, Any]


class ImpactGroup(BaseModel):
    dimension: str
    group: str
    screened: int
    shortlisted: int
    selection_rate: float
    impact_ratio: float | None
    flagged: bool


class AnalyticsSummary(BaseModel):
    window_from: datetime
    window_to: datetime
    counted_at: datetime
    """When the figures were counted: up to a minute ago (ADR-0137)."""
    funnel: list[Stage]
    outcomes: dict[str, int]
    rates: dict[str, float | None]
    jobs: list[JobApplications]
    duration: dict[str, float | int | None]
    times: dict[str, float | None]
    skills: list[SkillAverage]
    coding: dict[str, float | int | None]
    proctoring: Proctoring
    recruiters: list[RecruiterActivity]
    daily: list[Day]
    drop_off: list[DropOffStep]
    kpis: list[Kpi]
    adverse_impact: list[ImpactGroup]
    definitions: list[Definition]
    funnel_definitions: dict[str, str]
    adverse_impact_definition: str
    withheld: list[Literal["candidates", "proctoring"]]
    """Sections the reader may not see; they come back empty."""


class ScoreBand(BaseModel):
    category: Literal["strong", "good", "partial", "limited", "review"]
    screened: int
    known: int
    """How many of them have this result."""
    hits: int | None
    """For how many it went well; none for the interview, which has an average."""
    average: float | None
    low: float | None
    high: float | None
    """The 95% range of the share; none while there are too few to conclude from."""


class ScoreCorrelation(BaseModel):
    value: float
    low: float
    high: float
    people: int
    jobs: int


class ScoreComparison(BaseModel):
    kind: Literal["interview", "people", "decision", "work"]
    people: int
    jobs: int
    verdict: Literal["too_few", "goes_along", "no_link", "opposite"]
    correlation: ScoreCorrelation | None
    """None while there are too few to conclude from."""
    bands: list[ScoreBand]
    score_known: float | None
    score_unknown: float | None
    """The average resume score of those with this result, and of those without."""
    left_out: int
    """People turned away without an interview (`decision`)."""
    cautions: list[Literal["who_is_known", "saw_the_score", "both_by_ai", "several_versions"]]
    definition: str


class ScoreValidity(BaseModel):
    screened: int
    least_people: int
    least_each: int
    comparisons: list[ScoreComparison]
    definition: str


def _validity(result: Validity) -> ScoreValidity:
    definitions = dict(SCORE_RESULTS)
    return ScoreValidity(
        screened=result.screened,
        least_people=result.minimum["people"],
        least_each=result.minimum["each"],
        comparisons=[
            ScoreComparison(
                kind=one.kind,
                people=one.people,
                jobs=one.jobs,
                verdict=one.verdict,
                correlation=ScoreCorrelation(
                    value=round(one.correlation.value, 2),
                    low=round(one.correlation.low, 2),
                    high=round(one.correlation.high, 2),
                    people=one.correlation.people,
                    jobs=one.correlation.groups,
                )
                if one.correlation
                else None,
                bands=[
                    ScoreBand(
                        category=band.category,  # type: ignore[arg-type]
                        screened=band.screened,
                        known=band.known,
                        hits=band.hits,
                        average=band.average,
                        low=None if band.low is None else round(band.low, 4),
                        high=None if band.high is None else round(band.high, 4),
                    )
                    for band in one.bands
                ],
                score_known=one.score_known,
                score_unknown=one.score_unknown,
                left_out=one.left_out,
                cautions=one.cautions,
                definition=definitions[one.kind],
            )
            for one in result.comparisons
        ],
        definition=SCORE_VALIDITY,
    )


def _filters(
    date_from: datetime | None,
    date_to: datetime | None,
    recruiter: UUID | None,
    team: UUID | None,
    job: UUID | None,
    department: UUID | None,
    interview_status: str | None,
    candidate_status: str | None,
) -> DashboardFilters:
    return DashboardFilters(
        date_from=date_from,
        date_to=date_to,
        recruiter_id=recruiter,
        team_id=team,
        job_id=job,
        department_id=department,
        interview_status=interview_status,
        candidate_status=candidate_status,
    )


def _limits(principal: Principal) -> dict[str, Any]:
    """What the reader may see, as the dashboard decides it: someone who only reviews sees only
    their interviews; candidates need `candidates.view`, proctoring `reports.proctoring.view`."""
    can = principal.permissions
    return {
        "reviewer_only": principal.reviewer_only,
        "candidates": "candidates.view" in can,
        "proctoring": "reports.proctoring.view" in can,
    }


async def _kept_or_counted(
    request: Request,
    principal: Principal,
    name: str,
    filters: DashboardFilters,
    limits: dict[str, Any],
    count: Callable[[AsyncSession, ResourceScope], Awaitable[BaseModel]],
) -> Response:
    """The figures as JSON: a copy no older than a minute, made for a reader who sees exactly
    what this one sees, or counted now (ADR-0137)."""
    redis = get_redis(request)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        key = cache.key_of(
            name,
            principal.organization_id,
            await cache.last_change(session, principal.organization_id),
            reader=cache.reader_of(scope, limits.get("reviewer_only")),
            filters=filters,
            limits=limits,
        )
        figures = await cache.kept(redis, key)
        if figures is None:
            figures = (await count(session, scope)).model_dump_json().encode()
            await cache.keep(redis, key, figures)
    return Response(figures, media_type="application/json")


def _summary(result: Analytics) -> AnalyticsSummary:
    return AnalyticsSummary(
        window_from=result.window.start,
        window_to=result.window.end,
        counted_at=datetime.now(UTC),
        funnel=[Stage(**s) for s in result.funnel],
        outcomes=result.outcomes,
        rates=result.rates,
        jobs=[JobApplications(**j) for j in result.jobs],
        duration=result.duration,
        times=result.times,
        skills=[SkillAverage(**s) for s in result.skills],
        coding=result.coding,
        proctoring=Proctoring(**result.proctoring),
        recruiters=[RecruiterActivity(**r) for r in result.recruiters],
        daily=[Day(**d) for d in result.daily],
        drop_off=[DropOffStep(**d) for d in result.drop_off],
        kpis=[Kpi(**k) for k in result.kpis],
        adverse_impact=[ImpactGroup(**g) for g in result.adverse_impact],
        definitions=[
            Definition(key=m.key, group=m.group, unit=m.unit, definition=m.definition)
            for m in (*ANALYTICS, *KPIS)
        ],
        funnel_definitions=dict(FUNNEL),
        adverse_impact_definition=ADVERSE_IMPACT,
        withheld=result.withheld,  # type: ignore[arg-type]
    )


@router.get("/analytics", response_model=AnalyticsSummary)
async def get_analytics(
    request: Request,
    principal: ViewsAnalytics,
    date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    recruiter: UUID | None = None,
    team: UUID | None = None,
    job: UUID | None = None,
    department: UUID | None = None,
    interview_status: Annotated[InterviewStatus | None, Query(alias="interviewStatus")] = None,
    candidate_status: Annotated[HiringStatus | None, Query(alias="candidateStatus")] = None,
    baseline_minutes: Annotated[int, Query(alias="baselineMinutes", ge=1, le=60)] = 6,
) -> Response:
    """PRD §73's analytics, §74's funnel and §106's KPIs, within the reader's scope and under the
    dashboard's seven filters. `baselineMinutes` is the minutes a person would spend screening
    one resume (recruiter time saved)."""
    filters = _filters(
        date_from, date_to, recruiter, team, job, department, interview_status, candidate_status
    )
    limits = _limits(principal)

    async def count(session: AsyncSession, scope: ResourceScope) -> AnalyticsSummary:
        result = await analytics(
            session,
            scope,
            filters,
            now=datetime.now(UTC),
            baseline_minutes=baseline_minutes,
            **limits,
        )
        return _summary(result)

    asked = {**limits, "baseline_minutes": baseline_minutes}
    return await _kept_or_counted(request, principal, "summary", filters, asked, count)


@router.get("/analytics/score-validity", response_model=ScoreValidity)
async def get_score_validity(
    request: Request,
    principal: ViewsAnalytics,
    date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    recruiter: UUID | None = None,
    team: UUID | None = None,
    job: UUID | None = None,
    department: UUID | None = None,
    interview_status: Annotated[InterviewStatus | None, Query(alias="interviewStatus")] = None,
    candidate_status: Annotated[HiringStatus | None, Query(alias="candidateStatus")] = None,
) -> Response:
    """Whether the resume scores match what happened later: the interview, what people
    recommended, the decision and how the job went (ADR-0133). It never changes a weight."""
    filters = _filters(
        date_from, date_to, recruiter, team, job, department, interview_status, candidate_status
    )
    # Somebody who only reviews interviews sees no figures about all candidates.
    sees = "candidates.view" in principal.permissions and not principal.reviewer_only

    async def count(session: AsyncSession, scope: ResourceScope) -> ScoreValidity:
        return _validity(await score_validity(session, scope, filters, candidates=sees))

    limits = {"reviewer_only": principal.reviewer_only, "candidates": sees}
    return await _kept_or_counted(request, principal, "score-validity", filters, limits, count)


def _rows(table: str, result: Analytics) -> tuple[list[str], list[list[Any]]]:
    if table == "funnel":
        return ["stage", "count"], [[s["stage"], s["count"]] for s in result.funnel]
    if table == "jobs":
        return ["job_number", "title", "applications"], [
            [j["number"], j["title"], j["applications"]] for j in result.jobs
        ]
    if table == "skills":
        return ["skill", "average", "interviews"], [
            [s["skill"], s["average"], s["interviews"]] for s in result.skills
        ]
    if table == "recruiters":
        return ["name", "status_changes", "decisions", "interviews_scheduled", "reviews"], [
            [
                r["name"],
                r["status_changes"],
                r["decisions"],
                r["interviews_scheduled"],
                r["reviews"],
            ]
            for r in result.recruiters
        ]
    if table == "proctoring":
        return ["event", "count"], [[e["event"], e["count"]] for e in result.proctoring["by_event"]]
    if table == "daily":
        return ["day", "applications", "screened", "completed"], [
            [d["day"], d["applications"], d["screened"], d["completed"]] for d in result.daily
        ]
    if table == "kpis":
        return ["kpi", "group", "unit", "value", "measured_in"], [
            [k["key"], k["group"], k["unit"], scored(k["value"], k["unit"]), k["measured_in"] or ""]
            for k in result.kpis
        ]
    return ["dimension", "group", "screened", "shortlisted", "selection_rate", "impact_ratio"], [
        [
            g["dimension"],
            g["group"],
            g["screened"],
            g["shortlisted"],
            g["selection_rate"],
            "" if g["impact_ratio"] is None else g["impact_ratio"],
        ]
        for g in result.adverse_impact
    ]


@router.get("/analytics/export", response_class=Response)
async def export_analytics(
    request: Request,
    principal: ViewsAnalytics,
    table: Table,
    date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
    recruiter: UUID | None = None,
    team: UUID | None = None,
    job: UUID | None = None,
    department: UUID | None = None,
    interview_status: Annotated[InterviewStatus | None, Query(alias="interviewStatus")] = None,
    candidate_status: Annotated[HiringStatus | None, Query(alias="candidateStatus")] = None,
    baseline_minutes: Annotated[int, Query(alias="baselineMinutes", ge=1, le=60)] = 6,
) -> Response:
    """One of the page's tables as CSV, under the same filters; it also needs `reports.export`.
    Every export is audited (PRD §97 "report exported")."""
    if "reports.export" not in principal.permissions:
        raise ProblemError(403, "forbidden", "You don't have permission to do this")
    filters = _filters(
        date_from, date_to, recruiter, team, job, department, interview_status, candidate_status
    )
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        result = await analytics(
            session,
            scope,
            filters,
            now=datetime.now(UTC),
            baseline_minutes=baseline_minutes,
            **_limits(principal),
        )
        await record(
            session,
            principal.actor(request),
            "analytics.exported",
            "analytics",
            None,
            details={"table": table},
        )
    header, rows = _rows(table, result)
    return csv_response(f"analytics-{table}.csv", header, rows)
