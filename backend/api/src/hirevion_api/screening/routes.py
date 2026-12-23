"""Screening (PRD §15 to §18, §90): the configuration, screening a job's candidates, the ranked and
explained results, recruiter actions and export. Every job route goes through the reader's
resource scope first (ADR-0014)."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from decimal import Decimal
from io import BytesIO, StringIO
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Path, Query, Request
from fastapi.responses import Response
from openpyxl import Workbook
from sqlalchemy import and_, func, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.candidates.files import can_open
from hirevion_api.jobs.routes import reference
from hirevion_api.messages.routes import email_decision
from hirevion_api.pagination import (
    Page,
    PageParams,
    decode_cursor,
    encode_cursor,
    page_params,
    paginate,
)
from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_api.screening.schemas import (
    ActionRequest,
    ActionResult,
    ApplicationScreening,
    ApplicationState,
    Bucket,
    CandidateBrief,
    DecisionRequest,
    Eligibility,
    HistoryEntry,
    MatchCategory,
    RankedApplication,
    ResultSort,
    ResumeFile,
    ScreenAccepted,
    ScreeningConfigResponse,
    ScreeningConfigUpdate,
    ScreeningResultResponse,
    ScreeningSummary,
    ScreenRequest,
    SimilarityStatus,
    VerificationRequest,
)
from hirevion_core.access import UNSET
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.access.scope import resource_scope
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.ai.vectors import configured
from hirevion_core.db.search import like_escape
from hirevion_core.hiring.rounds import job_rounds
from hirevion_core.jobs import jobs
from hirevion_core.models import (
    Application,
    ApplicationHistory,
    Candidate,
    Document,
    Interview,
    Job,
    ScreeningResult,
)
from hirevion_core.models.listed import LISTED_CANDIDATE
from hirevion_core.screening import config, runner, verification, workflow
from hirevion_core.screening.config import Config
from hirevion_core.screening.eligibility import KEY_PATTERN, Verification
from hirevion_core.screening.runner import BUCKET_OF

router = api_router(tags=["screening"])

ViewsCandidates = Annotated[Principal, requires("candidates.view")]
ManagesCandidates = Annotated[Principal, requires("candidates.manage")]
ViewsJobs = Annotated[Principal, requires("jobs.view")]
ManagesJobs = Annotated[Principal, requires("jobs.create")]
ManagesOrganization = Annotated[Principal, requires("admin.organization.manage")]
# PRD §90-adjacent exports carry personal data out of the system: a recent password first.
Exports = Annotated[Principal, requires("candidates.view", step_up=True)]
Pages = Annotated[PageParams, Depends(page_params)]
# An eligibility item's key (C8-37): `r-` or `s-` and sixteen hex digits.
ItemKey = Annotated[str, Path(pattern=KEY_PATTERN, max_length=18)]
EXPORT_COLUMNS = (
    "Rank",
    "Candidate",
    "Match score",
    "Category",
    "Eligibility",
    "Stage",
    "Round",
    "Required skills",
    "Preferred skills",
    "Experience",
    "Relevant experience (months)",
    "Missing requirements",
    "Strengths",
    "Concerns",
    "Knock-outs",
)
# The other orders the results can be read in (C8-39), each highest first, then by rank.
SORTS = {
    "score": ScreeningResult.score,
    "must_have": ScreeningResult.must_have_score,
    "relevant_experience": ScreeningResult.relevant_months,
    "responsibilities": ScreeningResult.responsibilities_score,
    "required_coverage": ScreeningResult.required_coverage,
}
SUGGESTED = ("strong", "good")
ELIGIBILITY_NAMES = {"pass": "Eligible", "needs_review": "Needs review", "fail": "Not eligible"}
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _config(settings: Config) -> ScreeningConfigResponse:
    return ScreeningConfigResponse(
        weights=settings.weights,
        credits=settings.credits,
        thresholds=settings.thresholds,
        policies=settings.policies,
        blind=settings.blind,
        version=settings.version,
        inherited=settings.inherited,
        source=settings.source,  # type: ignore[arg-type]
    )


def _changes(body: ScreeningConfigUpdate) -> dict[str, Any]:
    sent = body.model_fields_set
    return {
        name: value if name in sent and value is not None else UNSET
        for name, value in (
            ("weights", body.weights),
            ("credits", body.credits),
            ("thresholds", body.thresholds),
            ("policies", body.policies),
            ("blind", body.blind),
        )
    }


async def _job_in_scope(session: AsyncSession, principal: Principal, job_id: UUID) -> Job:
    return await jobs.require_in_scope(
        session, job_id, await resource_scope(session, principal.user_id)
    )


# What a row of the ranking shows of a result (ADR-0132).
_ROW_OF_RESULT = load_only(
    ScreeningResult.id,
    ScreeningResult.score,
    ScreeningResult.skill_match,
    ScreeningResult.experience,
    ScreeningResult.knockouts,
    ScreeningResult.eligibility,
    ScreeningResult.criteria,
    ScreeningResult.match_category,
    ScreeningResult.scoring_version,
    ScreeningResult.relevant_months,
    ScreeningResult.total_months,
    ScreeningResult.semantic_similarity,
    ScreeningResult.similarity_model,
    ScreeningResult.versions,
    ScreeningResult.blind,
    ScreeningResult.created_at,
    raiseload=True,
)


def _brief(candidate: Candidate) -> CandidateBrief:
    return CandidateBrief(
        id=candidate.id,
        name=candidate.name,
        headline=candidate.headline,
        location=candidate.location,
        flags=candidate.flags,
    )


def _similarity(
    request: Request, result: ScreeningResult | None
) -> tuple[float | None, SimilarityStatus]:
    """The figure, only when it comes from today's embedding model: one of an earlier model means
    something else, and is being worked out again (ADR-0134)."""
    if result is None:
        return None, "none"
    state = request.app.state
    if getattr(state, "embedding_model", None) is None:
        state.embedding_model = configured(load_ai_settings())[0]
    if result.similarity_model == state.embedding_model:
        return result.semantic_similarity, "ready"
    waits = result.similarity_model is not None or "similarity" in (result.versions or {})
    return None, "rebuilding" if waits else "none"


def _result(
    request: Request, result: ScreeningResult, found: dict[str, Verification]
) -> ScreeningResultResponse:
    """The result as a recruiter sees it: its eligibility with the verifications laid over it,
    and the knock-outs that follow."""
    seen = verification.view(result, found)
    fields = {
        name: getattr(result, name)
        for name in ScreeningResultResponse.model_fields
        if name not in ("eligibility", "knockouts", "similarity_status")
    }
    value, status = _similarity(request, result)
    return ScreeningResultResponse.model_validate(
        {
            **fields,
            "eligibility": seen,
            "knockouts": verification.knockouts(result, seen),
            "semantic_similarity": value,
            "similarity_status": status,
        }
    )


def _ranked(
    request: Request,
    application: Application,
    result: ScreeningResult | None,
    candidate: Candidate,
    found: dict[str, Verification],
) -> RankedApplication:
    seen = verification.view(result, found)
    bucket = BUCKET_OF[seen["status"]] if seen else None
    category = result.match_category if result else None
    value, status = _similarity(request, result)
    return RankedApplication(
        application_id=application.id,
        rank=application.rank,
        stage=application.stage,  # type: ignore[arg-type]
        score=result.score if result else None,
        candidate=_brief(candidate),
        skill_match=result.skill_match if result else {},
        experience=result.experience if result else {},
        knockouts=verification.knockouts(result, seen),
        eligibility=seen["status"] if seen else None,
        bucket=bucket,  # type: ignore[arg-type]
        round_id=application.round_id,
        match_category=category,  # type: ignore[arg-type]
        scoring_version=result.scoring_version if result else None,
        relevant_months=result.relevant_months if result else None,
        total_months=result.total_months if result else None,
        top_skills=_top_skills(result),
        gaps=_gaps(result, seen),
        suggested=bucket == "eligible" and category in SUGGESTED,
        semantic_similarity=value,
        similarity_status=status,
        blind=result.blind if result else None,
        recruiter_id=application.recruiter_id,
        hiring_manager_id=application.hiring_manager_id,
        screened_at=result.created_at if result else None,
        language=(result.versions or {}).get("language") if result else None,
    )


def _top_skills(result: ScreeningResult | None) -> list[str]:
    skills = ((result.criteria or {}).get("skills") or []) if result else []
    shown = [s for s in skills if s.get("importance") == "required" and s.get("status") == "match"]
    order = {"professional": 0, "internship": 1, "project": 2, "mentioned": 3}
    shown.sort(key=lambda s: (order.get(str(s.get("level")), 4), -int(s.get("months") or 0)))
    return [str(s["name"]) for s in shown[:3]]


def _gaps(result: ScreeningResult | None, seen: dict[str, Any] | None) -> list[str]:
    if result is None:
        return []
    failed = [
        str(item["label"])
        for item in (seen or {}).get("items") or []
        if item.get("mandatory") and item.get("status") == "fail"
    ]
    missing = [
        str(s["name"])
        for s in (result.criteria or {}).get("skills") or []
        if s.get("importance") == "required" and s.get("status") == "no_match"
    ]
    return list(dict.fromkeys([*failed, *missing]))[:3]


def _states(applications: Sequence[Application]) -> ActionResult:
    return ActionResult(applications=[ApplicationState.model_validate(app) for app in applications])


async def _sorted(
    session: AsyncSession, statement: Any, sort: str, page: PageParams
) -> tuple[list[Application], str | None]:
    """A page of `statement` highest first by the `sort` column (none last), then by rank:
    keyset pagination, as `paginate` does for the rank."""
    value = func.coalesce(SORTS[sort], -1.0)
    order = f"{sort}:desc,rank,id"
    if page.cursor is not None:
        last, rank, identifier = decode_cursor(order, page.cursor)
        if not isinstance(last, Decimal) or not isinstance(rank, int):
            raise ProblemError(400, "invalid-cursor", "Invalid cursor", "Start again without one.")
        after = tuple_(Application.rank, Application.id) > tuple_(
            literal(rank), literal(identifier, Application.id.type)
        )
        statement = statement.where(or_(value < last, and_(value == last, after)))
    found = (
        await session.execute(
            statement.add_columns(value)
            .order_by(value.desc(), Application.rank, Application.id)
            .limit(page.limit + 1)
        )
    ).all()
    rows = [row[0] for row in found]
    if len(rows) <= page.limit:
        return rows, None
    last_row = found[page.limit - 1]
    cursor = encode_cursor(order, [Decimal(str(last_row[1])), last_row[0].rank, last_row[0].id])
    return rows[: page.limit], cursor


# Configuration


@router.get("/jobs/{job_id}/screening-config")
async def get_job_screening_config(
    job_id: UUID, request: Request, principal: ViewsJobs
) -> ScreeningConfigResponse:
    """The weights, knock-outs and blind mode the job's screening uses."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        return _config(await config.effective(session, job_id))


@router.put("/jobs/{job_id}/screening-config")
async def update_job_screening_config(
    job_id: UUID, body: ScreeningConfigUpdate, request: Request, principal: ManagesJobs
) -> ScreeningConfigResponse:
    """Gives the job its own configuration (starting from what it inherited). Turning blind
    screening off is the organisation's decision: it needs `admin.organization.manage`. Saving
    other settings while it is already off (the form sends the value back) is not turning it off."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        if (
            body.blind is False
            and "admin.organization.manage" not in principal.permissions
            and (await config.effective(session, job_id)).blind
        ):
            raise ProblemError(
                403,
                "blind-screening-locked",
                "Only an organisation administrator can turn blind screening off",
            )
        saved = await config.save(session, principal.actor(request), job_id, **_changes(body))
        return _config(saved)


@router.delete("/jobs/{job_id}/screening-config")
async def reset_job_screening_config(
    job_id: UUID, request: Request, principal: ManagesJobs
) -> ScreeningConfigResponse:
    """Drops the job's own configuration: it uses the organisation's default again."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        return _config(await config.reset(session, principal.actor(request), job_id))


@router.get("/screening-config")
async def get_screening_defaults(
    request: Request, principal: ManagesOrganization
) -> ScreeningConfigResponse:
    """The organisation's default screening configuration."""
    async with own_tenant(request, principal) as session:
        return _config(await config.effective(session, None))


@router.put("/screening-config")
async def update_screening_defaults(
    body: ScreeningConfigUpdate, request: Request, principal: ManagesOrganization
) -> ScreeningConfigResponse:
    async with own_tenant(request, principal) as session:
        saved = await config.save(session, principal.actor(request), None, **_changes(body))
        return _config(saved)


# Screening and results


@router.post("/jobs/{job_id}/screen", status_code=202)
async def screen_job(
    job_id: UUID, body: ScreenRequest, request: Request, principal: ManagesCandidates
) -> ScreenAccepted:
    """Screens the job's candidates in the background (PRD §90). Results that are still current
    are reused, so screening again costs nothing for unchanged candidates."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        queued = await runner.request_screening(
            session, principal.actor(request), job_id, body.application_ids, count=body.count
        )
        return ScreenAccepted(queued=queued)


@router.get("/jobs/{job_id}/screening-summary")
async def screening_summary(
    job_id: UUID, request: Request, principal: ViewsCandidates
) -> ScreeningSummary:
    """How far screening has got: for progress while it runs."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        stages = {
            row[0]: row[1]
            for row in await session.execute(
                select(Application.stage, func.count())
                .where(Application.job_id == job_id)
                .group_by(Application.stage)
            )
        }
        screened, unranked = (
            await session.execute(
                select(
                    func.count().filter(Application.screening_result_id.is_not(None)),
                    func.count().filter(
                        Application.stage == "parsed", Application.screening_result_id.is_(None)
                    ),
                ).where(Application.job_id == job_id)
            )
        ).one()
        ranked = (
            select(Application.bucket, ScreeningResult.match_category, func.count())
            .join(ScreeningResult, ScreeningResult.id == Application.screening_result_id)
            .where(Application.job_id == job_id, Application.rank.is_not(None))
            .group_by(Application.bucket, ScreeningResult.match_category)
        )
        buckets: dict[str, int] = {}
        categories: dict[str, int] = {}
        suggested = 0
        for bucket, category, count in await session.execute(ranked):
            if bucket:
                buckets[bucket] = buckets.get(bucket, 0) + count
            if category:
                categories[category] = categories.get(category, 0) + count
            if bucket == "eligible" and category in SUGGESTED:
                suggested += count
        return ScreeningSummary(
            applications=sum(stages.values()),
            screened=int(screened or 0),
            waiting=stages.get("parsed", 0) + stages.get("uploaded", 0),
            unranked=int(unranked or 0),
            stages=stages,
            buckets=buckets,
            categories=categories,
            suggested=suggested,
        )


@router.get("/jobs/{job_id}/screening-results")
async def screening_results(
    job_id: UUID,
    request: Request,
    principal: ViewsCandidates,
    page: Pages,
    stage: Annotated[str | None, Query(max_length=20)] = None,
    bucket: Bucket | None = None,
    category: MatchCategory | None = None,
    suggested: bool = False,
    sort: ResultSort = "rank",
    q: Annotated[
        str | None, Query(max_length=200, description="Part of the candidate's name or email.")
    ] = None,
    round: Annotated[
        UUID | Literal["none"] | None,
        Query(description="One of the job's rounds, or `none` for those in no round."),
    ] = None,
) -> Page[RankedApplication]:
    """The job's screened candidates (PRD §16): by rank (eligible first, then review, then
    not eligible; C8-39), or highest first by score, must-have score, relevant experience,
    responsibilities or required coverage. `suggested` keeps the suggested shortlist:
    eligible, and strong or good."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        statement = (
            select(Application)
            .outerjoin(ScreeningResult, ScreeningResult.id == Application.screening_result_id)
            .where(Application.job_id == job_id, Application.rank.is_not(None))
        )
        if stage:
            statement = statement.where(Application.stage == stage)
        if bucket:
            statement = statement.where(Application.bucket == bucket)
        if category:
            statement = statement.where(ScreeningResult.match_category == category)
        if round is not None:
            statement = statement.where(
                Application.round_id.is_(None) if round == "none" else Application.round_id == round
            )
        if suggested:
            statement = statement.where(
                Application.bucket == "eligible",
                ScreeningResult.match_category.in_(SUGGESTED),
            )
        if q and q.strip():
            part = f"%{like_escape(q.strip())}%"
            statement = statement.join(Candidate, Candidate.id == Application.candidate_id).where(
                or_(
                    Candidate.name.ilike(part, escape="\\"),
                    Candidate.email.ilike(part, escape="\\"),
                )
            )
        if sort == "rank":
            rows, next_cursor = await paginate(
                session, statement, [Application.rank, Application.id], page
            )
        else:
            rows, next_cursor = await _sorted(session, statement, sort, page)
        results = {
            result.id: result
            for result in (
                await session.scalars(
                    select(ScreeningResult)
                    .options(_ROW_OF_RESULT)
                    .where(
                        ScreeningResult.id.in_(
                            [row.screening_result_id for row in rows if row.screening_result_id]
                        )
                    )
                )
            ).all()
        }
        people = {
            person.id: person
            for person in (
                await session.scalars(
                    select(Candidate)
                    .options(*LISTED_CANDIDATE)
                    .where(Candidate.id.in_({row.candidate_id for row in rows}))
                )
            ).all()
        }
        found = await verification.verifications(session, [row.id for row in rows])
        # Each candidate's latest interview for the job (C8-25).
        interviews = {
            application_id: status
            for application_id, status in await session.execute(
                select(Interview.application_id, Interview.status)
                .where(Interview.application_id.in_([row.id for row in rows]))
                .distinct(Interview.application_id)
                .order_by(
                    Interview.application_id, Interview.created_at.desc(), Interview.id.desc()
                )
            )
        }
        return Page(
            items=[
                _ranked(
                    request,
                    row,
                    results.get(row.screening_result_id) if row.screening_result_id else None,
                    people[row.candidate_id],
                    found.get(row.id, {}),
                ).model_copy(update={"interview_status": interviews.get(row.id)})
                for row in rows
            ],
            next_cursor=next_cursor,
        )


@router.get("/applications/{application_id}/screening")
async def application_screening(
    application_id: UUID, request: Request, principal: ViewsCandidates
) -> ApplicationScreening:
    """One application's screening in full: every factor with its evidence, and its history."""
    async with own_tenant(request, principal) as session:
        application = await _application_in_scope(session, principal, application_id)
        candidate = await session.get_one(Candidate, application.candidate_id)
        resume = (
            await session.get(Document, application.document_id)
            if application.document_id
            else None
        )
        result = (
            await session.get(ScreeningResult, application.screening_result_id)
            if application.screening_result_id
            else None
        )
        history = await session.scalars(
            select(ApplicationHistory)
            .where(ApplicationHistory.application_id == application.id)
            .order_by(ApplicationHistory.created_at, ApplicationHistory.id)
        )
        found = await verification.verifications(session, [application.id])
        return ApplicationScreening(
            application_id=application.id,
            job_id=application.job_id,
            stage=application.stage,  # type: ignore[arg-type]
            rank=application.rank,
            candidate=_brief(candidate),
            resume=(
                ResumeFile(id=resume.id, filename=resume.filename, can_open=can_open(resume))
                if resume
                else None
            ),
            result=_result(request, result, found.get(application.id, {})) if result else None,
            history=[HistoryEntry.model_validate(entry) for entry in history],
        )


async def _application_in_scope(
    session: AsyncSession, principal: Principal, application_id: UUID
) -> Application:
    application = await session.get(Application, application_id)
    if application is None:
        raise NotFound("application-not-found", "No such application")
    try:
        await _job_in_scope(session, principal, application.job_id)
    except NotFound:  # out of reach looks the same as missing
        raise NotFound("application-not-found", "No such application") from None
    return application


@router.post("/applications/{application_id}/screening/requirements/{key}")
async def verify_requirement(
    application_id: UUID,
    key: ItemKey,
    body: VerificationRequest,
    request: Request,
    principal: ManagesCandidates,
) -> Eligibility:
    """Records a recruiter's word on one of the candidate's requirements or gate skills (C8-37):
    met or not, and why. It counts over what the resume showed, holds when the candidate is
    screened again, and is audited; the overall is worked out again with no AI call."""
    async with own_tenant(request, principal) as session:
        application = await _application_in_scope(session, principal, application_id)
        seen = await verification.verify(
            session, principal.actor(request), application.id, key, body.status, body.reason
        )
        await runner.rerank(session, application.job_id)  # buckets and order, no AI
        return Eligibility.model_validate(seen)


@router.delete("/applications/{application_id}/screening/requirements/{key}")
async def clear_requirement_verification(
    application_id: UUID, key: ItemKey, request: Request, principal: ManagesCandidates
) -> Eligibility:
    """Removes a recruiter's word on a requirement, so what the resume showed counts again."""
    async with own_tenant(request, principal) as session:
        application = await _application_in_scope(session, principal, application_id)
        seen = await verification.clear(session, principal.actor(request), application.id, key)
        await runner.rerank(session, application.job_id)
        return Eligibility.model_validate(seen)


# Actions


# The decisions that have an email, and what it is about.
EMAILED = {"shortlist": "shortlisted", "reject": "rejected"}


@router.post("/jobs/{job_id}/applications/actions")
async def act_on_applications(
    job_id: UUID, body: ActionRequest, request: Request, principal: ManagesCandidates
) -> ActionResult:
    """Shortlist, reject, hold, review or assign, for one candidate or many (PRD §18)."""
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, job_id)
        applications = await workflow.act(
            session,
            principal.actor(request),
            job_id,
            body.application_ids,
            body.action,
            reason=body.reason,
            user_id=body.user_id,
        )
        result = _states(applications)
        if body.email is not None:
            if body.action not in EMAILED:
                raise Invalid(
                    "no-email-for-action", "This action has no email of its own", field="email"
                )
            result.email = await email_decision(
                session, request, principal, body.application_ids, EMAILED[body.action], body.email
            )
        return result


async def _decide(
    request: Request,
    principal: Principal,
    candidate_id: UUID,
    body: DecisionRequest,
    action: Literal["shortlist", "reject"],
) -> ApplicationState:
    async with own_tenant(request, principal) as session:
        await _job_in_scope(session, principal, body.job_id)
        application = await session.scalar(
            select(Application).where(
                Application.candidate_id == candidate_id, Application.job_id == body.job_id
            )
        )
        if application is None:
            raise NotFound("application-not-found", "This candidate hasn't applied to that job")
        [changed] = await workflow.act(
            session,
            principal.actor(request),
            body.job_id,
            [application.id],
            action,
            reason=body.reason,
        )
        return ApplicationState.model_validate(changed)


@router.post("/candidates/{candidate_id}/shortlist")
async def shortlist_candidate(
    candidate_id: UUID, body: DecisionRequest, request: Request, principal: ManagesCandidates
) -> ApplicationState:
    """Shortlists the candidate for `job_id` (PRD §90)."""
    return await _decide(request, principal, candidate_id, body, "shortlist")


@router.post("/candidates/{candidate_id}/reject")
async def reject_candidate(
    candidate_id: UUID, body: DecisionRequest, request: Request, principal: ManagesCandidates
) -> ApplicationState:
    """Rejects the candidate for `job_id`, with a reason (PRD §90)."""
    return await _decide(request, principal, candidate_id, body, "reject")


# Export


def _cell(value: Any) -> Any:
    """A number stays a number (it sorts and filters as one); text a spreadsheet would run as
    a formula (CSV/formula injection) is prefixed so it can't."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return value
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA_STARTS) else text


def _rows(
    ranked: Sequence[tuple[Application, ScreeningResult | None, Candidate]],
    found: dict[UUID, dict[str, Verification]],
    rounds: dict[UUID, str],
) -> list[list[Any]]:
    rows = []
    for application, result, candidate in ranked:
        skills = result.skill_match if result else {}
        seen = verification.view(result, found.get(application.id, {}))
        rows.append(
            [
                _cell(application.rank),
                _cell(candidate.name),
                _cell(result.score if result else ""),
                _cell((result.match_category or "") if result else ""),
                _cell(ELIGIBILITY_NAMES[seen["status"]] if seen else ""),
                _cell(application.stage),
                _cell(rounds.get(application.round_id, "") if application.round_id else ""),
                _cell(skills.get("required_score", "")),
                _cell(skills.get("preferred_score", "")),
                _cell(result.experience.get("score", "") if result else ""),
                _cell(
                    result.relevant_months if result and result.relevant_months is not None else ""
                ),
                _cell("; ".join(result.missing) if result else ""),
                _cell("; ".join(result.strengths) if result else ""),
                _cell("; ".join(result.concerns) if result else ""),
                _cell("; ".join(verification.knockouts(result, seen))),
            ]
        )
    return rows


def _plain(value: Any) -> Any:
    """The cell as a spreadsheet cell: text needs no guard there (it is typed as text)."""
    if isinstance(value, str) and value.startswith("'") and value[1:].startswith(_FORMULA_STARTS):
        return value[1:]
    return value


@router.get("/jobs/{job_id}/screening-results/export")
async def export_screening_results(
    job_id: UUID,
    request: Request,
    principal: Exports,
    format: Literal["csv", "xlsx"] = "csv",
) -> Response:
    """The ranking as CSV or XLSX (PRD §18 "Export"); needs a recent password, and is audited."""
    async with own_tenant(request, principal) as session:
        job = await _job_in_scope(session, principal, job_id)
        ranked = await runner.ranking(session, job_id)
        names = {row.id: row.name for row in await job_rounds(session, job_id, archived=True)}
        rows = _rows(ranked, await verification.verifications(session, job_id=job_id), names)
        await record(
            session,
            principal.actor(request),
            "screening.exported",
            "job",
            job_id,
            details={"format": format, "rows": len(rows)},
        )
    name = f"{reference(job.number)}-ranking.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    if format == "csv":
        out = StringIO()
        writer = csv.writer(out)
        writer.writerow(EXPORT_COLUMNS)
        # Every cell went through `_cell`, which prefixes anything a spreadsheet would run as a
        # formula; that is what defusedcsv does.
        # nosemgrep: python.django.security.injection.csv-writer-injection.csv-writer-injection
        writer.writerows(rows)
        # A byte-order mark, so Excel reads names with accents as UTF-8.
        return Response(
            "\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers
        )
    workbook = Workbook()
    sheet = workbook.active
    if sheet is None:  # a new workbook always has its first sheet
        raise RuntimeError("openpyxl made a workbook without a sheet")
    sheet.title = "Ranking"
    sheet.append(list(EXPORT_COLUMNS))
    for row in rows:
        sheet.append([_plain(value) for value in row])
    for cells in sheet.iter_rows(min_row=2):
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # text, even if it starts with "=": never a formula
    data = BytesIO()
    workbook.save(data)
    return Response(
        data.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )
