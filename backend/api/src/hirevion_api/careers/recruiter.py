"""The careers page from the organisation's side (Q104; ADR-0151): its settings, which jobs are on
it, and what people sent with its form."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.careers.schemas import (
    CareersSettings,
    CareersSettingsBody,
    JobPostingBody,
    JobPostingResponse,
    PortalApplicationItem,
    SentFormResponse,
)
from hirevion_api.deps import get_db
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.routing import api_router
from hirevion_core.access.errors import NotFound
from hirevion_core.access.scope import resource_scope
from hirevion_core.careers import postings, status
from hirevion_core.careers.page import PageSettings, get_settings, public_page, save_settings
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.jobs.jobs import require_in_scope
from hirevion_core.models import Application, CandidateAccount, JobPosting

router = api_router(tags=["careers"])

ManagesOrganization = Annotated[Principal, requires("admin.organization.manage")]
ViewsJobs = Annotated[Principal, requires("jobs.view")]
ManagesJobs = Annotated[Principal, requires("jobs.create")]
ViewsCandidates = Annotated[Principal, requires("candidates.view")]


def _origin(request: Request) -> str:
    settings: IdentitySettings = request.app.state.identity
    return settings.candidate_origin.rstrip("/")


async def _settings(
    session: AsyncSession, request: Request, organization_id: UUID, page: PageSettings
) -> CareersSettings:
    shown = 0
    if page.enabled:
        statement = postings.shown_jobs(await public_page(session, organization_id))
        shown = (
            await session.scalar(
                select(func.count()).select_from(
                    statement.with_only_columns(JobPosting.job_id).subquery()
                )
            )
            or 0
        )
    return CareersSettings(
        slug=page.slug,
        enabled=page.enabled,
        intro=page.intro,
        privacy_url=page.privacy_url,
        saved=page.saved,
        url=f"{_origin(request)}/careers/{page.slug}",
        jobs_shown=shown,
    )


@router.get("/organization/careers")
async def get_careers_settings(request: Request, principal: ManagesOrganization) -> CareersSettings:
    """The organisation's careers page; off, with a suggested address, until someone saves it."""
    async with own_tenant(request, principal) as session:
        page = await get_settings(session, principal.organization_id)
        return await _settings(session, request, principal.organization_id, page)


@router.put("/organization/careers")
async def put_careers_settings(
    body: CareersSettingsBody, request: Request, principal: ManagesOrganization
) -> CareersSettings:
    """Opens or closes the page and sets its address and words; audited. A new address stops the
    old one at once."""
    async with own_tenant(request, principal) as session:
        page = await save_settings(
            session,
            principal.actor(request),
            slug=body.slug,
            enabled=body.enabled,
            intro=body.intro,
            privacy_url=body.privacy_url,
        )
        return await _settings(session, request, principal.organization_id, page)


@router.get("/jobs/{job_id}/posting")
async def get_job_posting(
    job_id: UUID, request: Request, principal: ViewsJobs
) -> JobPostingResponse:
    """The job's place on the careers page."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        posting = await postings.get_posting(session, job_id, scope)
    return JobPostingResponse.of(posting, _origin(request))


@router.put("/jobs/{job_id}/posting")
async def put_job_posting(
    job_id: UUID, body: JobPostingBody, request: Request, principal: ManagesJobs
) -> JobPostingResponse:
    """Shows the job on the careers page or takes it off, with its last day and the questions its
    form asks; audited. No answer to a question turns anyone away."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        posting = await postings.save_posting(
            session,
            principal.actor(request),
            job_id,
            scope,
            published=body.published,
            closes_on=body.closes_on,
            show_salary=body.show_salary,
            questions=[item.question() for item in body.questions],
        )
    return JobPostingResponse.of(posting, _origin(request))


@router.get("/applications/{application_id}/sent-forms")
async def list_sent_forms(
    application_id: UUID, request: Request, principal: ViewsCandidates
) -> list[SentFormResponse]:
    """What the person sent from the careers page for this application, newest first; empty for
    one that came another way."""
    async with own_tenant(request, principal) as session:
        application = await session.get(Application, application_id)
        if application is None:
            raise NotFound("application-not-found", "No such application")
        scope = await resource_scope(session, principal.user_id)
        await require_in_scope(session, application.job_id, scope)
        sent = await status.sent_forms(session, application_id)
    return [SentFormResponse.model_validate(item, from_attributes=True) for item in sent]


@router.get("/portal/applications")
async def list_portal_applications(
    request: Request, context: CurrentCandidate
) -> list[PortalApplicationItem]:
    """The signed-in candidate's own applications from the careers page, and where each stands:
    never a score, and a decision only once somebody wrote to them about it."""
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        found = await status.portal_applications(session, account)
    return [PortalApplicationItem.model_validate(item, from_attributes=True) for item in found]
