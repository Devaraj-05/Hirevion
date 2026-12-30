"""`/api/v1/careers/*`: an organisation's careers page for anyone (Q104; ADR-0151).

No route here takes a session, and none changes its answer for one. What is sent comes from the
pages on the candidates' host, so the CSRF check wants that origin (`auth/csrf.py`).

The form also works in a browser that runs no scripts: it is then posted by the browser itself,
which asks for a page (`Accept: text/html`) and is sent on to one, with a problem's code in the
address instead of a JSON answer.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import quote, urlencode
from uuid import UUID

from fastapi import Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from hirevion_api.brand_schema import candidate_brand
from hirevion_api.careers.schemas import (
    ApplicationSent,
    CareersConsentAsk,
    CareersFilters,
    CareersForm,
    CareersJobItem,
    CareersJobResponse,
    CareersOrganization,
    CareersPageResponse,
    CareersQuestion,
    CareersSalary,
    CareersSitemap,
    CareersSitemapJob,
    ConfirmationResponse,
)
from hirevion_api.deps import client_ip, get_db, get_redis, get_storage
from hirevion_api.pagination import PageParams, page_params, paginate
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.access.errors import AccessError, Gone
from hirevion_core.careers import applications, consent, forms, postings
from hirevion_core.careers.applications import LinkInfo
from hirevion_core.careers.page import PublicPage, find_organization, public_page
from hirevion_core.careers.postings import PostingFilters
from hirevion_core.documents.files import MAX_BYTES
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.models import JobPosting
from hirevion_core.ratelimit import RateLimiter, RateRule

router = api_router(tags=["careers"])

# Applications that would be kept, per hour. A university's students can share one address, so
# the limits are for programs, not for people. Fail closed: without Valkey nothing is taken.
APPLY_BY_IP = RateRule("careers-apply-ip", 30, 3600, fail_closed=True)
# From a browser that did no work for it (`forms.worked`).
PLAIN_BY_IP = RateRule("careers-plain-ip", 6, 3600, fail_closed=True)
APPLY_BY_NETWORK = RateRule("careers-apply-net", 200, 3600, fail_closed=True)
# Emails to one mailbox about one organisation's jobs, per day: nobody can have it flooded. The
# sender isn't told, or they would learn who had applied.
MAILS_BY_MAILBOX = RateRule("careers-mail", 5, 86_400, fail_closed=True)
LINKS_BY_IP = RateRule("careers-link-ip", 60, 60, fail_closed=True)
ANSWER = "answer_"

Params = Annotated[PageParams, Depends(page_params)]
Filter = Annotated[str | None, Query(max_length=200)]


def _organization(request: Request, page: PublicPage) -> CareersOrganization:
    settings: IdentitySettings = request.app.state.identity
    return CareersOrganization(
        slug=page.slug,
        brand=candidate_brand(page.brand),
        website=page.website,
        country=page.country,
        timezone=page.timezone,
        intro=page.intro,
        privacy_url=page.privacy_url,
        support_email=page.support_email or settings.support_email,
    )


@router.get("/careers/{slug}")
async def careers_page(
    slug: str,
    request: Request,
    params: Params,
    q: Filter = None,
    location: Filter = None,
    department: Filter = None,
    employment_type: Filter = None,
    work_model: Filter = None,
) -> CareersPageResponse:
    """An organisation's open jobs, newest first, with what they can be narrowed by."""
    db = get_db(request)
    organization_id = await find_organization(db, slug)
    filters = PostingFilters(q, location, employment_type, department, work_model)
    async with db.tenant(organization_id) as session:
        page = await public_page(session, organization_id)
        statement = postings.filtered(postings.shown_jobs(page), filters)
        total = await session.scalar(
            select(func.count()).select_from(
                statement.with_only_columns(JobPosting.job_id).subquery()
            )
        )
        rows, cursor = await paginate(
            session,
            statement,
            [JobPosting.published_at, JobPosting.job_id],
            params,
            descending=True,
        )
        jobs = await postings.public_jobs(session, rows)
        offered = await postings.facets(session, page)
    return CareersPageResponse(
        organization=_organization(request, page),
        total=total or 0,
        jobs=[CareersJobItem.of(job) for job in jobs],
        next_cursor=cursor,
        filters=CareersFilters.model_validate(offered, from_attributes=True),
    )


@router.get("/careers/{slug}/sitemap")
async def careers_sitemap(slug: str, request: Request) -> CareersSitemap:
    """Every open job on the page and when it last changed, for search engines."""
    db = get_db(request)
    organization_id = await find_organization(db, slug)
    async with db.tenant(organization_id) as session:
        page = await public_page(session, organization_id)
        jobs = await postings.sitemap(session, page)
    return CareersSitemap(jobs=[CareersSitemapJob(id=i, updated_at=at) for i, at in jobs])


@router.get("/careers/{slug}/jobs/{job_id}")
async def careers_job(
    slug: str,
    job_id: UUID,
    request: Request,
    locale: Annotated[str | None, Query(max_length=20)] = None,
) -> CareersJobResponse:
    """One job, with its form while it takes applications. Each answer carries a new ticket."""
    db = get_db(request)
    organization_id = await find_organization(db, slug)
    async with db.tenant(organization_id) as session:
        page = await public_page(session, organization_id)
        found = await postings.job_page(session, page, job_id)
    form = None
    if found.is_open:
        form = CareersForm(
            ticket=forms.issue(request.app.state.mail, job_id, datetime.now(UTC)),
            work_bits=forms.WORK_BITS,
            questions=[CareersQuestion.of(question) for question in found.questions],
            consents=[
                CareersConsentAsk(
                    purpose=ask.purpose,
                    required=ask.required,
                    text=ask.text,
                    policies=list(ask.policies),
                )
                for ask in consent.asks(page.brand.name, locale, future_days=page.future_days)
            ],
        )
    return CareersJobResponse(
        organization=_organization(request, page),
        job=CareersJobItem.of(found.job),
        is_open=found.is_open,
        description=found.description,
        responsibilities=found.responsibilities,
        qualifications=found.qualifications,
        experience_min=found.experience_min,
        experience_max=found.experience_max,
        salary=CareersSalary.model_validate(found.salary, from_attributes=True)
        if found.salary
        else None,
        form=form,
    )


def _wants_page(request: Request) -> bool:
    """A browser sending the form by itself, without the page's script."""
    return "text/html" in request.headers.get("accept", "")


def _to(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers={"Cache-Control": "no-store"})


@router.post(
    "/careers/{slug}/jobs/{job_id}/applications",
    status_code=202,
    response_model=ApplicationSent,
    responses={303: {"description": "To a page, for a browser that sent the form by itself."}},
)
async def send_application(
    slug: str,
    job_id: UUID,
    request: Request,
    response: Response,
    resume: Annotated[
        UploadFile | None, File(description="A PDF, DOCX, JPG or PNG of 10 MB at most.")
    ] = None,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    agree: Annotated[
        list[str] | None, Form(description="The purposes agreed to; one value for each.")
    ] = None,
    ticket: Annotated[str, Form(max_length=200)] = "",
    solution: Annotated[str, Form(max_length=40)] = "",
    home_page: Annotated[str, Form(description="Leave empty: people don't see this field.")] = "",
    locale: Annotated[str | None, Form(max_length=20)] = None,
) -> ApplicationSent | RedirectResponse:
    """Sends an application: an email asks the person to confirm it, and only then does it count.
    The answers to the job's own questions are fields named `answer_<id>`. The answer is the same
    whoever applies, and whether or not they applied before."""
    page = f"/careers/{quote(slug, safe='')}/jobs/{job_id}"
    try:
        await _receive(
            request,
            response,
            slug,
            job_id,
            applications.Form(
                name=name,
                email=email,
                phone=phone,
                answers=await _answers(request),
                agreed=frozenset(agree or ()),
                locale=locale,
            ),
            resume,
            ticket=ticket,
            solution=solution,
            trap=home_page,
        )
    except (AccessError, ProblemError) as error:
        if not _wants_page(request):
            raise
        field = getattr(error, "field", None)
        query = urlencode({"problem": error.code, **({"field": field} if field else {})})
        return _to(f"{page}?{query}#apply")
    return _to(f"{page}/sent") if _wants_page(request) else ApplicationSent()


async def _answers(request: Request) -> dict[str, str]:
    form = await request.form()  # read already, for the fields above
    return {
        key.removeprefix(ANSWER): value
        for key, value in form.items()
        if key.startswith(ANSWER) and isinstance(value, str)
    }


async def _receive(
    request: Request,
    response: Response,
    slug: str,
    job_id: UUID,
    form: applications.Form,
    resume: UploadFile | None,
    *,
    ticket: str,
    solution: str,
    trap: str,
) -> None:
    now, ip = datetime.now(UTC), client_ip(request)
    db, redis, blobs = get_db(request), get_redis(request), get_storage(request)
    organization_id = await find_organization(db, slug)
    async with db.tenant(organization_id) as session:
        page = await public_page(session, organization_id)
        found = await postings.open_job(session, page, job_id, now)
        if found is None:
            raise Gone("job-closed", "This job no longer takes applications")
        job, posting = found
        read = forms.read(request.app.state.mail, ticket, job_id, now)
        if trap.strip():
            return  # a program: told the same as everyone, and nothing is kept
        data = await resume.read(MAX_BYTES + 1) if resume is not None else b""
        checked = await applications.check_form(page, posting, form, data, now)
        rule = APPLY_BY_IP if forms.worked(ticket, solution) else PLAIN_BY_IP
        await enforce(request, response, rule, ip)
        await enforce(request, response, APPLY_BY_NETWORK, forms.network(ip))
        if not await forms.use(redis, read, _digest(form, data)):
            return  # the same form again (a second press, a retry): it was taken the first time
        try:
            mailbox = hashlib.sha256(
                f"{organization_id}:{checked.email.casefold()}".encode()
            ).hexdigest()
            allowed = await RateLimiter(redis).hit(MAILS_BY_MAILBOX, mailbox)
            await applications.keep(
                session,
                page,
                job,
                checked,
                data,
                (resume.filename if resume is not None else None) or "",
                blobs,
                settings=request.app.state.identity,
                now=now,
                write=allowed.allowed,
                ip=ip,
                user_agent=request.headers.get("user-agent"),
            )
        except BaseException:
            await forms.give_back(redis, read)
            raise


def _digest(form: applications.Form, data: bytes) -> str:
    """What a form says, as one short value: the same form sent twice has the same."""
    said = [form.name, form.email, form.phone, sorted(form.answers.items()), sorted(form.agreed)]
    return hashlib.sha256(json.dumps(said).encode() + b"\0" + data).hexdigest()


def _confirmation(info: LinkInfo) -> ConfirmationResponse:
    return ConfirmationResponse(
        state=info.state,
        job_title=info.job_title,
        company=info.company,
        email=info.email,
        filename=info.filename,
        account_token=info.account_token,
    )


@router.get("/careers/confirmations/{token}", dependencies=[Depends(rate_limited(LINKS_BY_IP))])
async def careers_confirmation(token: str, request: Request) -> ConfirmationResponse:
    """What the link in the email is about. Opening it changes nothing: mail programs open links
    by themselves."""
    return _confirmation(await applications.look(get_db(request), token))


@router.post(
    "/careers/confirmations/{token}",
    response_model=ConfirmationResponse,
    responses={303: {"description": "To a page, for a browser that sent the form by itself."}},
    dependencies=[Depends(rate_limited(LINKS_BY_IP))],
)
async def confirm_application(
    token: str, request: Request
) -> ConfirmationResponse | RedirectResponse:
    """Confirms the address: the application now counts, and the recruiting team sees it."""
    try:
        info = await applications.confirm(
            get_db(request),
            token,
            settings=request.app.state.identity,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except AccessError:
        if not _wants_page(request):
            raise
        info = None
    if _wants_page(request) or info is None:
        return _to(f"/careers/confirm/{quote(token, safe='')}")
    return _confirmation(info)
