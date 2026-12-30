"""Protected details candidates may volunteer (audit Q95; ADR-0143).

Three doors, and no fourth: the candidate reads, changes and deletes their own answers in the
portal; an organisation admin switches the questions on after taking legal advice; and an
organisation admin reads figures about groups. No route gives a person's answers, or whether they
gave any, to anyone but that person."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.csv_export import csv_response
from hirevion_api.deps import get_db
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.models import CandidateAccount, User
from hirevion_core.protected_details import figures, questions, service
from hirevion_core.protected_details.vault import Vault
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["protected-details"])
portal_router = api_router(tags=["portal"])

Admins = Annotated[Principal, requires("admin.organization.manage")]
AdminsAgain = Annotated[Principal, requires("admin.organization.manage", step_up=True)]
CHANGES_BY_ACCOUNT = RateRule("portal-protected-details", 30, 3600, fail_closed=True)
Year = Annotated[int, Query(ge=2020, le=2100, description="The calendar year people applied in.")]

QuestionKey = Literal[
    "sex", "age_band", "disability", "caste_category", "race_ethnicity", "veteran"
]


# The organisation's settings


class CountryQuestions(BaseModel):
    country: Literal["IN", "US", "other"]
    questions: list[QuestionKey]


class ProtectedDetailsSettingsResponse(BaseModel):
    enabled: bool
    country: Literal["IN", "US", "other"]
    questions: list[QuestionKey]
    least_group: int
    """No figure is about fewer people than this."""
    keep_days: int
    advice_confirmed_at: datetime | None
    advice_confirmed_by: str | None
    advice_note: str | None
    countries: list[CountryQuestions]
    ready: bool
    """Whether the server has the key the answers are sealed with."""


class ProtectedDetailsSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    country: Literal["IN", "US", "other"]
    questions: list[QuestionKey] = Field(max_length=len(questions.OPTIONS))
    least_group: int = Field(10, ge=5, le=100)
    keep_days: int = Field(730, ge=30, le=3650)
    advice_taken: bool = False
    """The admin confirms now that legal advice was taken: needed to switch it on, and again
    after the country changes."""
    advice_note: str | None = Field(None, max_length=service.NOTE_MAX)


async def _settings(
    session: AsyncSession, settings: service.Settings
) -> ProtectedDetailsSettingsResponse:
    who = None
    if settings.advice_confirmed_by is not None:
        user = await session.get(User, settings.advice_confirmed_by)
        who = user.name if user is not None else None
    return ProtectedDetailsSettingsResponse(
        enabled=settings.enabled,
        country=settings.country,  # type: ignore[arg-type]
        questions=list(settings.questions),  # type: ignore[arg-type]
        least_group=settings.least_group,
        keep_days=settings.keep_days,
        advice_confirmed_at=settings.advice_confirmed_at,
        advice_confirmed_by=who,
        advice_note=settings.advice_note,
        countries=[
            CountryQuestions(country=country, questions=list(asked))  # type: ignore[arg-type]
            for country, asked in questions.COUNTRIES.items()
        ],
        ready=Vault().ready,
    )


@router.get("/organization/protected-details")
async def get_protected_details_settings(
    request: Request, principal: Admins
) -> ProtectedDetailsSettingsResponse:
    """Whether candidates are asked for protected details, and which."""
    async with own_tenant(request, principal) as session:
        found = await service.settings_of(session, principal.organization_id)
        return await _settings(session, found)


@router.put("/organization/protected-details")
async def change_protected_details_settings(
    body: ProtectedDetailsSettingsUpdate, request: Request, principal: AdminsAgain
) -> ProtectedDetailsSettingsResponse:
    """409 `legal-advice-required` until an admin confirms that legal advice was taken."""
    async with own_tenant(request, principal) as session:
        changed = await service.change_settings(
            session,
            principal.actor(request),
            service.Change(
                enabled=body.enabled,
                country=body.country,
                questions=body.questions,
                least_group=body.least_group,
                keep_days=body.keep_days,
                advice_taken=body.advice_taken,
                advice_note=body.advice_note,
            ),
        )
        return await _settings(session, changed)


# Figures about groups


class _Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class FairnessGroup(_Read):
    group: str
    people: int | None
    went_on: int | None
    shown: Literal["exact", "at_most", "at_least", "hidden"]
    rate: float | None
    low: float | None
    high: float | None
    impact_ratio: float | None
    ratio_exact: bool
    flagged: bool | None
    p_value: float | None
    share: float | None


class FairnessStep(_Read):
    step: Literal["shortlisted", "interviewed", "selected", "resume_score", "interview_score"]
    people: int
    went_on: int
    median: float | None
    groups: list[FairnessGroup]
    unknown: int | None


class FairnessGap(_Read):
    group: str
    people: int
    average: float
    difference: float
    low: float
    high: float


class FairnessQuestion(_Read):
    question: str
    steps: list[FairnessStep]
    gaps: dict[str, list[FairnessGap]]


class GroupFigures(_Read):
    year: int
    as_of: date | None
    least_group: int
    people: int
    answered: int | None
    questions: list[FairnessQuestion]


async def _figures(
    request: Request, session: AsyncSession, principal: Principal, year: int, action: str
) -> figures.Figures:
    settings = await service.settings_of(session, principal.organization_id)
    if not settings.enabled:
        raise ProblemError(
            409, "not-switched-on", "Candidates aren't asked for these details in your settings"
        )
    found = await figures.figures(session, principal.organization_id, settings, year)
    await record(
        session,
        principal.actor(request),
        action,
        "organization",
        principal.organization_id,
        details={"year": year},
    )
    return found


@router.get("/analytics/group-figures")
async def get_group_figures(request: Request, principal: Admins, year: Year) -> GroupFigures:
    """Selection rates, impact ratios and score gaps by the groups people said they belong to,
    for the whole organisation. Anything about too few people is hidden, and so is what would
    give it away. Each look is audited."""
    async with own_tenant(request, principal) as session:
        found = await _figures(
            request, session, principal, year, "protected_details.figures_viewed"
        )
        return GroupFigures.model_validate(found)


@router.get("/analytics/group-figures/audit", response_class=Response)
async def export_bias_audit_figures(
    request: Request, principal: AdminsAgain, year: Year
) -> Response:
    """The same figures as CSV in the form an independent bias audit uses (New York City, 6 RCNY
    § 5-301): by sex, by race and ethnicity, and by both. It isn't the audit: an independent
    auditor makes that."""
    async with own_tenant(request, principal) as session:
        found = await _figures(
            request, session, principal, year, "protected_details.figures_exported"
        )
        rows = figures.audit_rows(found)
    return csv_response(f"bias-audit-figures-{year}.csv", figures.AUDIT_COLUMNS, rows)


# The candidate's own answers


class ProtectedQuestion(BaseModel):
    question: QuestionKey
    options: list[str]


class OwnProtectedDetails(BaseModel):
    questions: list[ProtectedQuestion]
    """Empty when the company has stopped asking."""
    declined: str
    """The answer for "I'd rather not say", which every question has."""
    answers: dict[str, str]
    answered_on: date | None
    keep_until: date | None
    keep_days: int
    notice_version: str
    notice: list[str]


class OwnProtectedDetailsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: dict[QuestionKey, Annotated[str, Field(max_length=60)] | None]
    agreed: bool
    notice_version: str = Field(max_length=100)


async def _own(
    session: AsyncSession, organization_id: UUID, account: CandidateAccount
) -> OwnProtectedDetails:
    found = await service.own_answers(
        session, organization_id, account.candidate_id, account.locale
    )
    if found is None:
        raise ProblemError(404, "not-asked", "The company doesn't ask this")
    kept = found.kept
    return OwnProtectedDetails(
        questions=[
            ProtectedQuestion(
                question=question,  # type: ignore[arg-type]
                options=list(questions.OPTIONS[question]),
            )
            for question in found.questions
        ],
        declined=questions.DECLINED,
        answers=kept.answers if kept else {},
        answered_on=kept.answered_on if kept else None,
        keep_until=kept.keep_until if kept else None,
        keep_days=found.keep_days,
        notice_version=found.notice_version,
        notice=list(found.notice),
    )


@portal_router.get("/portal/protected-details")
async def get_own_protected_details(
    request: Request, response: Response, context: CurrentCandidate
) -> OwnProtectedDetails:
    """The questions and the candidate's own answers; 404 `not-asked` when the company doesn't
    ask and nothing is kept."""
    response.headers["Cache-Control"] = "no-store"
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        return await _own(session, context.organization_id, account)


@portal_router.put("/portal/protected-details")
async def save_own_protected_details(
    body: OwnProtectedDetailsUpdate, request: Request, response: Response, context: CurrentCandidate
) -> OwnProtectedDetails:
    """Keeps the answers, in place of any from before. A question left out isn't kept."""
    await enforce(request, response, CHANGES_BY_ACCOUNT, str(context.account_id))
    response.headers["Cache-Control"] = "no-store"
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await service.answer(
            session,
            context.organization_id,
            account.candidate_id,
            cast("dict[str, str | None]", body.answers),
            agreed=body.agreed,
            notice_version=body.notice_version,
            locale=account.locale,
        )
        return await _own(session, context.organization_id, account)


@portal_router.delete("/portal/protected-details", status_code=204)
async def delete_own_protected_details(
    request: Request, response: Response, context: CurrentCandidate
) -> None:
    """Deletes the answers at once. It works after the company stopped asking, too."""
    await enforce(request, response, CHANGES_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await service.forget(session, context.organization_id, account.candidate_id)
