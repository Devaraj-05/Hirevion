"""The desktop's interview routes, as `docs/api/contracts/interview-session.md` writes them
(SP-09). Every call carries the interview-session token for the path's interview with a fresh
DPoP proof (ADR-0021); none takes a recruiter's cookie."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from fastapi import Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.candidate_auth.deps import InterviewSession, where
from hirevion_api.deps import get_db, get_redis, get_storage
from hirevion_api.identity_check import asked_body
from hirevion_api.interview_session.schemas import (
    AccommodationBody,
    AccommodationCreated,
    AccommodationsSummary,
    AppChallenge,
    AppCheckBody,
    AppCheckResponse,
    BriefingLanguage,
    BriefingLanguageBody,
    BriefingResponse,
    CompleteBody,
    CompleteResponse,
    ConsentBody,
    ConsentResponse,
    KeptDays,
    Notice,
    NoticeGroup,
    NoticeItem,
    PolicyText,
    QuestionState,
    SessionState,
    StartBody,
    StartResponse,
    StateResponse,
    SystemCheckBody,
    SystemCheckResponse,
    WorkspaceBody,
)
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.candidate_portal.notices import current_policies
from hirevion_core.desktop import app_check
from hirevion_core.identity_check import service as identity_check
from hirevion_core.interview_languages import LanguagePack, pack_for
from hirevion_core.interview_session import preparation
from hirevion_core.interview_session.attempts import TAKEN, attempt_of
from hirevion_core.interview_session.briefing import briefing
from hirevion_core.interview_session.conductor import Conductor, MediaUnavailable, SessionView
from hirevion_core.interview_session.media import MediaControl
from hirevion_core.interview_session.open_apps import load_open_apps_settings, open_apps_policy
from hirevion_core.interview_session.preparation import CheckReport, ConsentAnswer
from hirevion_core.interviews import browser
from hirevion_core.interviews.language import change_language, choices
from hirevion_core.interviews.lifecycle import By
from hirevion_core.interviews.plan import ensure_plan
from hirevion_core.models import Interview
from hirevion_core.models import InterviewSession as SessionRow
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["interview-session"])

# A turn costs a model call: a desktop answering faster than this is a script. The per-interview
# limit applies once the token is checked (so nobody else can spend it); the per-IP one is a
# ceiling high enough for a test centre's candidates behind one address.
ANSWERS_BY_INTERVIEW = RateRule("iv-answer", 30, 60)
ANSWERS_BY_IP = RateRule("iv-answer-ip", 600, 60)
PREPARATION_BY_IP = RateRule("iv-prepare", 300, 60)
# One question and one answer before the start, and one of each every ten minutes after it.
APP_CHECK_BY_INTERVIEW = RateRule("iv-app-check", 20, 60)


def media(request: Request) -> MediaControl | None:
    return cast(MediaControl | None, getattr(request.app.state, "media", None))


def interview_clock(request: Request) -> Callable[[], datetime]:
    """The clock an interview's times are kept by: the real one, except in tests that simulate a
    whole interview, which pace it by the answers (an interview asks until its time is used,
    and simulated answers are instant). Production never sets `app.state.interview_clock`."""
    return getattr(request.app.state, "interview_clock", None) or (lambda: datetime.now(UTC))


def conductor(request: Request) -> Conductor:
    ai = getattr(request.app.state, "ai", None)
    return Conductor(
        get_db(request),
        get_redis(request),
        llm=ai.llm if ai is not None else None,
        media=media(request),
        origin="api",
        clock=interview_clock(request),
    )


def _by(request: Request, principal: InterviewSession) -> By:
    place = where(request)
    return By("candidate", str(principal.account_id), place["ip"], place["user_agent"])


def state_body(view: SessionView) -> SessionState:
    question = view.question
    return SessionState(
        status=view.status,
        started_at=view.started_at,
        deadline_at=view.deadline_at,
        remaining_seconds=view.remaining_seconds,
        third_eye=view.third_eye,  # type: ignore[arg-type]
        records=list(view.records),  # type: ignore[arg-type]
        identity_stills=view.identity_stills,
        workspace=view.workspace,  # type: ignore[arg-type]
        question=QuestionState(
            id=UUID(question.id),
            index=question.index,
            text=question.text,
            type=question.type,
            time_limit_seconds=question.time_limit_seconds,
            workspace=question.workspace,  # type: ignore[arg-type]
            languages=question.languages,
        )
        if question is not None
        else None,
        voice=view.voice,  # type: ignore[arg-type]
        stage=view.stage,
        message=view.message,
        notice=view.notice,
        waiting_until=view.waiting_until,
        interviewer_away=view.interviewer_away,
    )


async def _load(session: AsyncSession, interview_id: UUID) -> Interview:
    interview = await session.get(Interview, interview_id)
    if interview is None:
        raise ProblemError(404, "interview-not-found", "No such interview")
    return interview


async def _load_open(
    session: AsyncSession, request: Request, interview_id: UUID, principal: InterviewSession
) -> Interview:
    """The interview, if the candidate may still prepare for it: it can be started, or rejoined
    once from the laptop that started it (one attempt, C8-9). A cached session token never
    reopens a taken interview."""
    interview = await _load(session, interview_id)
    row = await session.get(SessionRow, interview.id)
    found = attempt_of(interview, row, jkt=principal.claims.jkt, now=interview_clock(request)())
    if found.state in ("available", "reconnect"):
        return interview
    if found.state == "elsewhere":
        raise ProblemError(
            409, "interview-other-device", "This interview was started on another device"
        )
    if found.state == "expired":
        raise ProblemError(410, "interview-expired", "The interview's window has closed")
    if found.state == "not_open":
        raise ProblemError(409, "interview-not-open", "The interview's window hasn't opened yet")
    if interview.status in TAKEN:
        raise ProblemError(409, "interview-already-taken", "This interview has already been taken")
    if interview.status == "cancelled":
        raise ProblemError(403, "interview-not-available", "This interview was cancelled")
    raise ProblemError(409, "resume-limit-reached", "The interview can no longer be resumed")


@router.get("/interviews/{interview_id}/briefing")
async def interview_briefing(
    interview_id: UUID, request: Request, principal: InterviewSession
) -> BriefingResponse:
    """§30's instructions and the consent notice, purpose by purpose, before the system check."""
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _load_open(session, request, interview_id, principal)
        await ensure_plan(session, interview)  # lost or failed: asked for again (C8-10)
        return await _briefing(session, interview, principal.claims.client)


@router.put(
    "/interviews/{interview_id}/briefing/language",
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def choose_interview_language(
    interview_id: UUID, body: BriefingLanguageBody, request: Request, principal: InterviewSession
) -> BriefingResponse:
    """The candidate asks for the interview in another language, before it starts and only where
    the recruiter allows it (ADR-0161). The answer is the briefing in that language."""
    async with get_db(request).tenant(principal.organization_id) as session:
        await _load_open(session, request, interview_id, principal)
        interview = await session.get_one(
            Interview, interview_id, with_for_update=True, populate_existing=True
        )
        await change_language(session, interview, body.language, _by(request, principal))
        return await _briefing(session, interview, principal.claims.client)


def _language(pack: LanguagePack) -> BriefingLanguage:
    return BriefingLanguage(code=pack.code, name=pack.name, own_name=pack.own_name)  # type: ignore[arg-type]


async def _briefing(
    session: AsyncSession, interview: Interview, client: str = "app"
) -> BriefingResponse:
    result = await briefing(
        session,
        interview,
        open_apps=open_apps_policy(load_open_apps_settings()),
        client=client,
    )
    identity = asked_body(await identity_check.asked_of(session, interview))
    return BriefingResponse(
        instructions=result.instructions,
        mandatory_checks=result.mandatory_checks,
        notice=Notice(
            version=result.notice_version,
            groups=[NoticeGroup(key=g.key, title=g.title, text=g.text) for g in result.groups],  # type: ignore[arg-type]
            items=[
                NoticeItem(purpose=i.purpose, group=i.group, text=i.text, required=i.required)
                for i in result.notice
            ],
            rights=result.rights,
            policies=[
                PolicyText(key=p.key, title=p.title, version=p.version, body=p.body)
                for p in current_policies(result.locale)
            ],
            declined=result.declined,
        ),
        accommodations=AccommodationsSummary(requested=result.requested, approved=result.approved),
        third_eye=result.third_eye,  # type: ignore[arg-type]
        language=_language(pack_for(interview.locale)),
        language_choices=[_language(pack) for pack in choices(interview)],
        duration_minutes=result.duration_minutes,
        support_email=result.support_email,
        kept_days=KeptDays(**result.kept_days),
        identity_check=identity,
        app_rules=result.app_rules,
        open_apps=result.open_apps,
    )


@router.post(
    "/interviews/{interview_id}/system-checks",
    status_code=201,
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def record_system_check(
    interview_id: UUID, body: SystemCheckBody, request: Request, principal: InterviewSession
) -> SystemCheckResponse:
    """The desktop's system check (§29); it passes when every mandatory check passed."""
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _load_open(session, request, interview_id, principal)
        row = await preparation.record_system_check(
            session,
            interview,
            app_version=body.app_version,
            os=body.os,
            results=[CheckReport(r.check, r.status, r.value, r.detail) for r in body.results],
            client=principal.claims.client,
        )
        return SystemCheckResponse(
            id=row.id, passed=row.passed, failed_mandatory=row.failed_mandatory
        )


def _app_policy() -> app_check.Policy:
    return app_check.app_check_policy(app_check.load_app_check_settings())


@router.post(
    "/interviews/{interview_id}/app-check/challenge",
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def ask_the_app(
    interview_id: UUID, request: Request, response: Response, principal: InterviewSession
) -> AppChallenge:
    """A number for the app to sign, so that its answer can't be an old one (ADR-0115). During
    the interview the number comes with the proctoring heartbeat instead."""
    await enforce(request, response, APP_CHECK_BY_INTERVIEW, f"ask:{interview_id}")
    nonce = await app_check.challenge(get_redis(request), interview_id, principal.claims.jkt)
    return AppChallenge(nonce=nonce)


@router.post(
    "/interviews/{interview_id}/app-check",
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def check_the_app(
    interview_id: UUID,
    body: AppCheckBody,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> AppCheckResponse:
    """What the app says it is, compared with the releases this server knows. Before the start
    and, answering a heartbeat, during the interview."""
    await enforce(request, response, APP_CHECK_BY_INTERVIEW, f"say:{interview_id}")
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _load(session, interview_id)
        checked, _ = await app_check.answer(
            session,
            get_redis(request),
            interview,
            body.statement,
            jkt=principal.claims.jkt,
            policy=_app_policy(),
            now=interview_clock(request)(),
        )
    return AppCheckResponse(
        outcome=checked.outcome,  # type: ignore[arg-type]
        reasons=list(checked.reasons),
        may_start=checked.may_start,
        minimum_version=checked.minimum_version,
        download_url=checked.download_url,
    )


@router.post(
    "/interviews/{interview_id}/consents",
    status_code=201,
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def record_consents(
    interview_id: UUID, body: ConsentBody, request: Request, principal: InterviewSession
) -> ConsentResponse:
    """The candidate's answer to each purpose of the current notice (§30, §83)."""
    place = where(request)
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _load_open(session, request, interview_id, principal)
        # A photo taken before they said no to it goes at once (ADR-0162).
        refused = [i.purpose for i in body.items if not i.accepted]
        if await identity_check.has_photos(session, interview.id, refused):
            await identity_check.delete_photos(
                session,
                interview.id,
                cast(identity_check.Deletes, get_storage(request)),
                datetime.now(UTC),
                identity_check.kinds_of(refused),
            )
        row = await preparation.record_consent(
            session,
            interview,
            notice_version=body.notice_version,
            answers=[ConsentAnswer(i.purpose, i.accepted) for i in body.items],
            ip=place["ip"],
            user_agent=place["user_agent"],
            client=principal.claims.client,
        )
        return ConsentResponse(id=row.id, complete=row.complete, missing=row.missing)


@router.post(
    "/interviews/{interview_id}/accommodations",
    status_code=201,
    dependencies=[Depends(rate_limited(PREPARATION_BY_IP))],
)
async def request_accommodation(
    interview_id: UUID, body: AccommodationBody, request: Request, principal: InterviewSession
) -> AccommodationCreated:
    """Asks for accommodations; a recruiter decides in the web app."""
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _load_open(session, request, interview_id, principal)
        row = await preparation.request_accommodation(
            session, interview, body.kinds, body.note, _by(request, principal)
        )
        return AccommodationCreated(id=row.id, status=row.status)  # type: ignore[arg-type]


@router.post("/interviews/{interview_id}/start")
async def start_interview(
    interview_id: UUID, body: StartBody, request: Request, principal: InterviewSession
) -> StartResponse:
    """Starts the interview, or resumes it after a disconnect under its resume policy; returns
    the LiveKit room and a participant token that can do nothing else."""
    if media(request) is None:
        raise ProblemError(503, "media-unavailable", "The interview service isn't available")
    # A browser has no app to check: `start` lets it in only where the recruiter said so.
    if _app_policy() == "require" and not browser.is_browser(principal.claims.client):
        async with get_db(request).tenant(principal.organization_id) as session:
            interview = await _load(session, interview_id)
            await app_check.require_verified(
                session, interview, principal.claims.jkt, now=interview_clock(request)()
            )
    try:
        result = await conductor(request).start(
            principal.organization_id,
            interview_id,
            account_id=principal.account_id,
            system_check_id=body.system_check_id,
            consent_id=body.consent_id,
            token_expires_at=principal.claims.expires_at,
            by=_by(request, principal),
            device_jkt=principal.claims.jkt,
            client=principal.claims.client,
        )
    except MediaUnavailable as error:
        raise ProblemError(
            503, "media-unavailable", "The interview service isn't available; try again"
        ) from error
    token = result.media
    if token is None:
        raise ProblemError(503, "media-unavailable", "The interview service isn't available")
    return StartResponse(
        livekit_url=token.url,
        room=token.room,
        participant_identity=token.identity,
        participant_token=token.token,
        token_expires_at=token.expires_at,
        state=state_body(result.view),
    )


@router.get("/interviews/{interview_id}/session")
async def interview_session_state(
    interview_id: UUID, request: Request, principal: InterviewSession
) -> StateResponse:
    """The interview's state, for recovery after the app restarts."""
    view = await conductor(request).session_state(principal.organization_id, interview_id)
    return StateResponse(state=state_body(view))


@router.post(
    "/interviews/{interview_id}/workspace",
    status_code=202,
    dependencies=[Depends(rate_limited(ANSWERS_BY_IP))],
)
async def save_workspace(
    interview_id: UUID,
    body: WorkspaceBody,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> None:
    """A snapshot of the coding question's code, saved as the candidate types."""
    await enforce(request, response, ANSWERS_BY_INTERVIEW, f"ws:{interview_id}")
    await conductor(request).workspace(
        principal.organization_id,
        interview_id,
        body.question_id,
        language=body.language,
        content=body.content,
    )


@router.post("/interviews/{interview_id}/complete")
async def complete_interview(
    interview_id: UUID, body: CompleteBody, request: Request, principal: InterviewSession
) -> CompleteResponse:
    """Ends the interview; the desktop then drains its upload queue before closing."""
    status = await conductor(request).complete(
        principal.organization_id, interview_id, body.reason, by=_by(request, principal)
    )
    return CompleteResponse(status=status)
