"""Assigning interviews (PRD §24): a candidate for a job plus a template version gives an
interview with §24's nine fields and a pinned policy snapshot (PRD §80). Also rescheduling,
cancelling, reviewers, and reading interviews within the resource scope (ADR-0014).

Bulk assignment creates what it can and skips the rest with a reason, so a recruiter sees which
candidates were left out and why (SP-07a exit criterion).
"""

from __future__ import annotations

import zoneinfo
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import (
    ResourceScope,
    interview_scope_clause,
    job_scope_clause,
    reviewed_clause,
)
from hirevion_core.db.search import like_escape
from hirevion_core.hiring.rounds import round_of
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity_check.rules import rule_for_new_interview
from hirevion_core.interview_languages import pack_for
from hirevion_core.interviews import booking, browser, invitations
from hirevion_core.interviews.language import require_known
from hirevion_core.interviews.lifecycle import AWAITING, STATUS_GROUPS, By, record_event, transition
from hirevion_core.interviews.plan import queue_plan
from hirevion_core.interviews.templates import (
    PROCTORING_PRESETS,
    InterviewRules,
    interview_rules,
    require_allowed,
    standard_template,
)
from hirevion_core.models import (
    Application,
    BookingPage,
    Candidate,
    Interview,
    InterviewEvent,
    InterviewQuestionPlan,
    InterviewReviewer,
    InterviewTemplate,
    InterviewTemplateVersion,
    Invitation,
    Job,
    MailDelivery,
    Organization,
    User,
)
from hirevion_core.models.coding import CODING_WEIGHT_MAX
from hirevion_core.models.interview import ACTIVE_STATUSES
from hirevion_core.outbox import publish_event
from hirevion_core.screening.engine import record_stage
from hirevion_core.webhooks.events import announce, announce_scheduled, interview_data

MAX_BULK = 200
MAX_WINDOW = timedelta(days=30)
REASON_MAX = 1000
MAX_REVIEWERS = 10
POLICY_VERSION = 1
# The system checks (PRD §29, and the desktop contract's two extras) a candidate must pass, by
# proctoring level; a required third eye adds its own.
MANDATORY_CHECKS: dict[str, tuple[str, ...]] = {
    "off": ("microphone", "speaker", "network"),
    "basic": ("camera", "microphone", "speaker", "network", "privacy"),
    "standard": (
        "camera",
        "microphone",
        "speaker",
        "screen_capture",
        "network",
        "privacy",
        "media_foundation",
    ),
    "strict": (
        "camera",
        "microphone",
        "speaker",
        "screen_capture",
        "network",
        "displays",
        "privacy",
        "media_foundation",
    ),
}
# One attempt (C8-9, product owner 2026-11-22): after a crash or a lost connection the candidate
# may rejoin once, within 2 minutes, from the laptop that started; the clock keeps running.
RESUME_POLICY = {
    "grace_seconds": 120,
    "max_interruptions": 1,
    "pause_timer": False,
    "same_device": True,
}
UNASSIGNABLE_STAGES = ("uploaded", "rejected")
# Skip codes that mean the request's own input was wrong (a single assignment answers 422).
INPUT_CODES = frozenset(
    {"invalid-window", "window-past", "window-too-short", "window-too-long", "coding-too-long"}
)
CODING_ROOM_MINUTES = 10
"""The least time a coding question leaves for the other questions (C8-11)."""
LENGTH_MINUTES = (15, 90)
"""The length a recruiter may set when scheduling (C8-25)."""


@dataclass(frozen=True, slots=True)
class CodingChoice:
    """The coding question as the recruiter set it when scheduling (C8-11, owner 2026-11-22)."""

    enabled: bool
    languages: Sequence[str] = ("python",)
    minutes: int = 20
    difficulty: str = "medium"
    weight: int | None = None
    """How much it counts in the result, 0 to 50 percent (Q77); None: the template's say."""
    run_examples: bool = True
    """Whether the candidate may run their code on the question's examples (ADR-0141)."""


@dataclass(frozen=True, slots=True)
class Assignment:
    application_ids: Sequence[UUID]
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    """The window, the same for all of them; none when they choose their own time."""
    offer: booking.Offer | None = None
    """New times for them to choose from (ADR-0122)."""
    booking_page_id: UUID | None = None
    """Or the job's times that are offered already."""
    template_id: UUID | None = None
    """None: each job's own interview template (PRD §11)."""
    template_version: int | None = None
    """None: the template's current version."""
    timezone: str | None = None
    reviewer_ids: Sequence[UUID] = ()
    invite: bool = True
    coding: CodingChoice | None = None
    """None: the template's coding setting."""
    duration_minutes: int | None = None
    """The interview's length, set when scheduling (C8-25); None: the template's."""
    language: str | None = None
    """The language it is held in (ADR-0161); None: the template's."""
    language_choice: bool | None = None
    """Whether the candidate may ask for another one before the start; None: the template's."""
    browser: bool | None = None
    """Whether it may be taken in a browser instead of the Windows app (ADR-0164); None: no."""


@dataclass(frozen=True, slots=True)
class Skipped:
    application_id: UUID
    code: str
    reason: str


@dataclass(slots=True)
class AssignResult:
    created: list[Interview] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class InterviewFilters:
    status_group: str | None = None
    status: str | None = None
    job_id: UUID | None = None
    candidate_id: UUID | None = None
    query: str | None = None
    """Part of the candidate's name or the job's title, or the IV- number."""


@dataclass(frozen=True, slots=True)
class InterviewDetail:
    interview: Interview
    candidate: Candidate
    job: Job
    template_name: str
    reviewers: list[User]
    events: list[InterviewEvent]
    invitations: list[Invitation]
    deliveries: dict[UUID, MailDelivery]
    """What became of each invitation's email, by `Invitation.delivery_id` (ADR-0121)."""


def _now() -> datetime:
    return datetime.now(UTC)


def coding_policy(
    version: InterviewTemplateVersion, choice: CodingChoice | None, default_weight: int = 0
) -> dict[str, Any]:
    """The interview's coding question: the recruiter's choice when scheduling, else the
    template's (C8-11). How much it counts is the first of the recruiter's, the template's and
    the organisation's that says so, and nothing when no coding question is asked (Q77)."""
    enabled = bool(version.coding.get("enabled")) if choice is None else choice.enabled
    said = choice.weight if choice is not None else None
    if said is None:
        said = version.coding.get("weight")
    weight = (default_weight if said is None else int(said)) if enabled else 0
    if choice is None:
        return {**dict(version.coding), "weight": weight, "source": "template"}
    return {
        "enabled": choice.enabled,
        "languages": list(choice.languages),
        "minutes": choice.minutes,
        "difficulty": choice.difficulty,
        "weight": weight,
        "source": "scheduling",
        # Only said when it's off: every interview from before may run them (`examples_allowed`).
        **({} if choice.run_examples else {"run_examples": False}),
    }


def policy_snapshot(
    version: InterviewTemplateVersion,
    coding: CodingChoice | None = None,
    default_weight: int = 0,
) -> dict[str, Any]:
    """The interview's operating rules, copied once from its template version: they never change
    afterwards, whatever happens to the template (PRD §80)."""
    level = version.proctoring_level
    mandatory = list(MANDATORY_CHECKS[level])
    if version.third_eye == "required":
        mandatory.append("third_eye")
    return {
        "policy_version": POLICY_VERSION,
        "proctoring_level": level,
        "checks": list(PROCTORING_PRESETS[level]),
        "third_eye": version.third_eye,
        "language_choice": version.language_choice,
        "recording": dict(version.recording),
        "coding": coding_policy(version, coding, default_weight),
        "question_count": version.question_count,
        "question_types": list(version.question_types),
        "difficulty": dict(version.difficulty),
        "skills": [dict(item) for item in version.skills],
        "use_resume": version.use_resume,
        "use_jd": version.use_jd,
        "adaptive_follow_ups": version.adaptive_follow_ups,
        "rubric": [dict(item) for item in version.rubric],
        "mandatory_checks": mandatory,
        "resume": dict(RESUME_POLICY),
        "accommodations": [],
    }


def check_window(
    starts_at: datetime, expires_at: datetime, duration_minutes: int, *, now: datetime
) -> None:
    if starts_at.tzinfo is None or expires_at.tzinfo is None:
        raise Invalid("invalid-window", "Give the window with a time zone", field="starts_at")
    if expires_at <= starts_at:
        raise Invalid("invalid-window", "The window must close after it opens", field="expires_at")
    if expires_at <= now:
        raise Invalid("window-past", "The window must close in the future", field="expires_at")
    if expires_at - starts_at < timedelta(minutes=duration_minutes):
        raise Invalid(
            "window-too-short",
            f"The window must be at least the interview's {duration_minutes} minutes long",
            field="expires_at",
        )
    if expires_at - starts_at > MAX_WINDOW:
        raise Invalid("window-too-long", "Keep the window to 30 days at most", field="expires_at")


def _timezone(value: str | None, fallback: str) -> str:
    zone = value or fallback
    if zone not in zoneinfo.available_timezones():
        raise Invalid("invalid-timezone", "Unknown time zone", field="timezone")
    return zone


async def _reviewers(session: AsyncSession, reviewer_ids: Sequence[UUID]) -> list[UUID]:
    ids = list(dict.fromkeys(reviewer_ids))
    if len(ids) > MAX_REVIEWERS:
        raise Invalid("too-many-reviewers", "Choose up to 10 reviewers", field="reviewer_ids")
    if not ids:
        return []
    found = set(
        (
            await session.scalars(
                select(User.id).where(User.id.in_(ids), User.status != "disabled")
            )
        ).all()
    )
    if found != set(ids):
        raise Invalid(
            "invalid-reviewer", "Choose reviewers in this organisation", field="reviewer_ids"
        )
    return ids


async def _version(
    session: AsyncSession, template_id: UUID, version: int | None
) -> InterviewTemplateVersion | None:
    template = await session.get(InterviewTemplate, template_id)
    if template is None or template.status != "active":
        return None
    number = version if version is not None else template.current_version
    return await session.get(InterviewTemplateVersion, (template_id, number))


async def _next_number(session: AsyncSession) -> int:
    current = await session.scalar(select(func.coalesce(func.max(Interview.number), 0)))
    return int(current or 0) + 1


async def _insert(session: AsyncSession, interview: Interview) -> None:
    """Adds the interview with the next free number, retrying if another took it."""
    for _ in range(5):
        interview.number = await _next_number(session)
        try:
            async with session.begin_nested():
                session.add(interview)
                await session.flush()
        except IntegrityError as error:
            if "uq_interviews_organization_id_number" in str(error.orig):
                continue
            if "uq_interviews_active_application" in str(error.orig):
                raise Conflict(
                    "already-assigned", "This candidate already has an interview for this job"
                ) from error
            raise
        return
    raise Conflict("busy", "Too many interviews created at once; try again")


async def _set_reviewers(
    session: AsyncSession, actor: Actor, interview: Interview, reviewer_ids: Sequence[UUID]
) -> None:
    for user_id in reviewer_ids:
        session.add(
            InterviewReviewer(
                organization_id=interview.organization_id,
                interview_id=interview.id,
                user_id=user_id,
                created_by=actor.user_id,
            )
        )
    await session.flush()


async def _require_open_application(session: AsyncSession, interview: Interview) -> None:
    """An interview is not (re)sent for a candidate who has been rejected since it was made."""
    application = await session.get_one(Application, interview.application_id)
    if application.stage in UNASSIGNABLE_STAGES:
        raise Conflict(
            "application-closed", "This candidate was rejected: reopen them before inviting"
        )


APPROVAL_NEEDED = "questions-not-approved"
HELD = "invitation.held"
"""The history's entry for an invitation that waits for the questions to be approved."""


async def questions_approved(session: AsyncSession, interview: Interview) -> bool:
    """Whether a recruiter approved this interview's questions as they stand now."""
    plan = await session.get(InterviewQuestionPlan, interview.id)
    return plan is not None and plan.status == "ready" and plan.approved_version == plan.version


async def _require_approval(session: AsyncSession, interview: Interview) -> None:
    """With `plan_approval` on, a first invitation waits until a recruiter approved the
    questions. Only the invitation: a candidate who has one is never stopped at the door."""
    if interview.invited_at is not None:
        return
    if (await interview_rules(session)).plan_approval and not await questions_approved(
        session, interview
    ):
        raise Conflict(
            APPROVAL_NEEDED, "Approve this interview's questions first, then it can be sent"
        )


async def invite(
    session: AsyncSession,
    actor: Actor | None,
    interview: Interview,
    *,
    settings: IdentitySettings,
    now: datetime | None = None,
) -> Invitation:
    """Sends the invitation: a scheduled interview becomes invited (and its application moves to
    `interview`); an invited one gets its invitation again, with a fresh link."""
    moment = now or _now()
    by = By.user(actor) if actor else By.system()
    if interview.status not in ("scheduled", "invited"):
        raise Conflict(
            "not-invitable", "Only a scheduled or invited interview can be sent its invitation"
        )
    if interview.status == "scheduled":
        await _require_open_application(session, interview)
        await _require_approval(session, interview)
    sent = await invitations.send(
        session,
        interview,
        "invitation",
        settings=settings,
        now=moment,
        sent_by=actor.user_id if actor else None,
    )
    if interview.status == "scheduled":
        await transition(session, interview, "invited", "invited", by, now=moment)
        await stage_for_interview(session, interview, actor_id=actor.user_id if actor else None)
    else:
        await record_event(
            session, interview, "invitation.resent", by, from_status=interview.status
        )
    await session.flush()
    return sent


async def _assign_one(
    session: AsyncSession,
    actor: Actor,
    assignment: Assignment,
    application: Application,
    job: Job,
    candidate: Candidate,
    organization: Organization,
    reviewer_ids: list[UUID],
    settings: IdentitySettings,
    now: datetime,
    standard: Callable[[], Awaitable[UUID]],
    rules: InterviewRules,
    window: tuple[datetime, datetime],
    page: BookingPage | None,
) -> Interview | Skipped:
    def skip(code: str, reason: str) -> Skipped:
        return Skipped(application.id, code, reason)

    if job.status != "open":
        return skip("job-not-open", "The job isn't open")
    if page is not None and page.job_id != job.id:
        return skip("other-job", "These times are for another job")
    if application.stage in UNASSIGNABLE_STAGES:
        return skip("stage", f"Candidates at the {application.stage} stage can't be interviewed")
    if not candidate.email:
        return skip("no-email", "The candidate has no email address to invite")
    active = await session.scalar(
        select(Interview.id).where(
            Interview.application_id == application.id, Interview.status.in_(ACTIVE_STATUSES)
        )
    )
    if active is not None:
        return skip("already-assigned", "The candidate already has an interview for this job")
    # The chosen template, else the round's, else the job's, else the organisation's standard one
    # (C8-25, ADR-0124).
    held_for = await round_of(session, application)
    template_id = (
        assignment.template_id
        or (held_for.interview_template_id if held_for is not None else None)
        or job.interview_template_id
        or await standard()
    )
    version = await _version(session, template_id, assignment.template_version)
    if version is None:
        return skip("template-unavailable", "The template is archived or has no such version")
    minutes = assignment.duration_minutes or version.duration_minutes
    starts_at, expires_at = window
    try:
        if page is None:
            check_window(starts_at, expires_at, minutes, now=now)
        elif page.slot_minutes < minutes:
            raise Invalid("window-too-short", f"The times are shorter than its {minutes} minutes")
    except Invalid as error:
        return skip(error.code, error.title)
    choice = assignment.coding
    if choice is not None and choice.enabled:
        room = minutes - CODING_ROOM_MINUTES
        if choice.minutes > room:
            return skip(
                "coding-too-long",
                f"The coding question can take at most {max(room, 0)} of the {minutes} minutes",
            )
    timezone = _timezone(assignment.timezone, organization.timezone)
    held_in = pack_for(assignment.language or version.language)
    interview = Interview(
        organization_id=application.organization_id,
        number=0,
        application_id=application.id,
        candidate_id=candidate.id,
        job_id=job.id,
        round_id=held_for.id if held_for is not None else None,
        template_id=template_id,
        template_version=version.version,
        status="scheduled",
        starts_at=starts_at,
        expires_at=expires_at,
        booking_page_id=page.id if page is not None else None,
        timezone=timezone,
        locale=held_in.locale or organization.default_locale,
        duration_minutes=minutes,
        policy={
            **policy_snapshot(version, assignment.coding, rules.coding_weight),
            **await rule_for_new_interview(session, application.organization_id),
            "language_choice": version.language_choice
            if assignment.language_choice is None
            else assignment.language_choice,
            "browser": browser.choice(assignment.browser, organisation=rules.browser),
        },
        questions=[dict(item) for item in version.questions],
        team_id=job.team_id,
        recruiter_id=job.recruiter_id or actor.user_id,
        created_by=actor.user_id,
        reschedule_count=0,
        calendar_sequence=0,
    )
    try:
        await _insert(session, interview)
    except Conflict as error:
        if error.code == "already-assigned":
            return skip(error.code, error.title)
        raise
    await record_event(
        session,
        interview,
        "created",
        By.user(actor),
        from_status=None,
        details={
            "application_id": str(application.id),
            "template_id": str(template_id),
            "template_version": version.version,
            "language": held_in.code,
        },
    )
    await publish_event(
        session,
        interview.organization_id,
        "interview.created",
        {
            "interview_id": str(interview.id),
            "candidate_id": str(candidate.id),
            "job_id": str(job.id),
            "application_id": str(application.id),
            "status": interview.status,
        },
        key=str(interview.id),
    )
    await announce(
        session, interview.organization_id, "interview.created", interview_data(interview)
    )
    if page is None:
        await announce_scheduled(session, interview)
    await queue_plan(session, interview)  # the worker prepares its questions (C8-10)
    await _set_reviewers(session, actor, interview, reviewer_ids)
    if assignment.invite and rules.plan_approval:
        # The recruiter reads the questions first; approving them sends this invitation.
        await record_event(session, interview, HELD, By.user(actor), from_status="scheduled")
    elif assignment.invite:
        await invite(session, actor, interview, settings=settings, now=now)
    return interview


async def _when(
    session: AsyncSession,
    actor: Actor,
    assignment: Assignment,
    scope: ResourceScope,
    job: Job | None,
    now: datetime,
) -> tuple[tuple[datetime, datetime], BookingPage | None]:
    """The window the interviews get: the one the recruiter set or, for those who choose their
    own time, how long they have to (ADR-0122)."""
    chosen = assignment.booking_page_id
    if assignment.offer is None and chosen is None:
        if assignment.starts_at is None or assignment.expires_at is None:
            raise Invalid("invalid-window", "Give the window", field="starts_at")
        return (assignment.starts_at, assignment.expires_at), None
    if assignment.starts_at is not None or assignment.expires_at is not None:
        raise Invalid("invalid-window", "Give a window or times to choose from", field="starts_at")
    if job is None:
        return (now, now), None  # no candidate was found: each is skipped before this is used
    if chosen is not None:
        page = await booking.get_page(session, chosen, scope)
    elif assignment.offer is not None:
        page = await booking.create_page(session, actor, job, assignment.offer, now=now)
    end = await booking.closes_at(session, page)
    if page.closed_at is not None or end is None or end <= now:
        raise Invalid("no-times", "Offer at least one time that can still be taken", field="times")
    return (now, end), page


async def assign(
    session: AsyncSession,
    actor: Actor,
    assignment: Assignment,
    scope: ResourceScope,
    *,
    settings: IdentitySettings,
    now: datetime | None = None,
) -> AssignResult:
    """Creates an interview for each application that can have one; skips the others."""
    moment = now or _now()
    low, high = LENGTH_MINUTES
    if assignment.duration_minutes is not None and not low <= assignment.duration_minutes <= high:
        raise Invalid("invalid-duration", f"Use {low} to {high} minutes", field="duration_minutes")
    if assignment.language is not None:
        require_known(assignment.language)
    ids = list(dict.fromkeys(assignment.application_ids))
    if not ids or len(ids) > MAX_BULK:
        raise Invalid(
            "invalid-selection",
            f"Choose 1 to {MAX_BULK} candidates",
            field="application_ids",
        )
    if assignment.template_id is not None:
        version = await _version(session, assignment.template_id, assignment.template_version)
        if version is None:
            raise Invalid(
                "template-unavailable",
                "Choose an active template and one of its versions",
                field="template_id",
            )
        if assignment.starts_at is not None and assignment.expires_at is not None:
            check_window(
                assignment.starts_at,
                assignment.expires_at,
                assignment.duration_minutes or version.duration_minutes,
                now=moment,
            )
    rules = await interview_rules(session)
    browser.choice(assignment.browser, organisation=rules.browser)
    choice = assignment.coding
    if choice is not None and choice.enabled:
        require_allowed(choice.languages, rules.languages)
        if choice.weight is not None and not 0 <= choice.weight <= CODING_WEIGHT_MAX:
            raise Invalid(
                "invalid-coding-weight",
                f"Coding can count for 0 to {CODING_WEIGHT_MAX} percent",
                field="coding",
            )
    reviewer_ids = await _reviewers(session, assignment.reviewer_ids)
    organization = await session.get_one(Organization, actor.organization_id)
    _timezone(assignment.timezone, organization.timezone)
    rows = {
        row[0].id: (row[0], row[1], row[2])
        for row in await session.execute(
            select(Application, Job, Candidate)
            .join(Job, Job.id == Application.job_id)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .where(
                Application.id.in_(ids),
                job_scope_clause(scope),
            )
        )
    }
    standard_id: UUID | None = None

    async def standard() -> UUID:
        """The standard template, found or made once per request, and only when needed."""
        nonlocal standard_id
        if standard_id is None:
            standard_id = await standard_template(session, actor)
        return standard_id

    result = AssignResult()
    job_of_page = next((rows[one][1] for one in ids if one in rows), None)
    window, page = await _when(session, actor, assignment, scope, job_of_page, moment)
    for application_id in ids:
        found = rows.get(application_id)
        if found is None:
            result.skipped.append(
                Skipped(application_id, "application-not-found", "No such application")
            )
            continue
        application, job, candidate = found
        outcome = await _assign_one(
            session,
            actor,
            assignment,
            application,
            job,
            candidate,
            organization,
            reviewer_ids,
            settings,
            moment,
            standard,
            rules,
            window,
            page,
        )
        if isinstance(outcome, Skipped):
            result.skipped.append(outcome)
        else:
            result.created.append(outcome)
    if page is not None and assignment.offer is not None and not result.created:
        await session.delete(page)  # nobody is left to choose from it
        await session.flush()
    if len(ids) > 1:
        await record(
            session,
            actor,
            "interviews.assigned",
            "organization",
            actor.organization_id,
            details={
                "created": len(result.created),
                "skipped": [
                    {"application_id": str(item.application_id), "code": item.code}
                    for item in result.skipped
                ],
            },
        )
    return result


# Reading


def interviews_statement(
    scope: ResourceScope,
    filters: InterviewFilters,
    *,
    reviewer_only: UUID | None = None,
) -> Select[Interview]:
    """The interviews `scope` reaches that match `filters`; with `reviewer_only`, just those
    that user reviews (the interviewer role). The caller orders and pages it."""
    statement = select(Interview).where(interview_scope_clause(scope))
    if reviewer_only is not None:
        statement = statement.where(reviewed_clause(reviewer_only))
    if filters.status_group is not None:
        statement = statement.where(Interview.status.in_(STATUS_GROUPS[filters.status_group]))
        if filters.status_group == "awaiting":
            statement = statement.where(
                exists(
                    select(Application.id).where(
                        Application.id == Interview.application_id,
                        Application.hiring_status.in_(AWAITING),
                    )
                )
            )
    if filters.status is not None:
        statement = statement.where(Interview.status == filters.status)
    if filters.job_id is not None:
        statement = statement.where(Interview.job_id == filters.job_id)
    if filters.candidate_id is not None:
        statement = statement.where(Interview.candidate_id == filters.candidate_id)
    if filters.query and filters.query.strip():
        query = filters.query.strip()
        escaped = like_escape(query)
        conditions: list[ColumnElement[bool]] = [
            exists(
                select(Candidate.id).where(
                    Candidate.id == Interview.candidate_id,
                    Candidate.name.ilike(f"%{escaped}%", escape="\\"),
                )
            ),
            exists(
                select(Job.id).where(
                    Job.id == Interview.job_id, Job.title.ilike(f"%{escaped}%", escape="\\")
                )
            ),
        ]
        digits = query.upper().removeprefix("IV-").lstrip("0")
        if digits.isdigit() and len(digits) <= 9:
            conditions.append(Interview.number == int(digits))
        statement = statement.where(or_(*conditions))
    return statement


async def in_scope(session: AsyncSession, interview_id: UUID, scope: ResourceScope) -> bool:
    """Whether `scope` itself reaches the interview: not only as one of its reviewers."""
    found = await session.scalar(
        select(Interview.id).where(interview_scope_clause(scope), Interview.id == interview_id)
    )
    return found is not None


async def get_interview(
    session: AsyncSession,
    interview_id: UUID,
    scope: ResourceScope,
    *,
    reviewer_only: UUID | Literal[False] | None = False,
    lock: bool = False,
) -> Interview:
    """The interview, if `scope` reaches it. A route that is for its reviewers too passes
    `reviewer_only`: None lets them in beside whoever the scope lets in, and a user's id lets in
    that reviewer alone (the interviewer role). Left out, being a reviewer opens nothing."""
    reached = interview_scope_clause(scope)
    if reviewer_only is None:
        reached = or_(reached, reviewed_clause(scope.user_id))
    elif reviewer_only is not False:
        reached = and_(reached, reviewed_clause(reviewer_only))
    statement = select(Interview).where(reached, Interview.id == interview_id)
    if lock:
        statement = statement.with_for_update()
    interview = await session.scalar(statement)
    if interview is None:
        raise NotFound("interview-not-found", "No such interview")
    return interview


async def describe(session: AsyncSession, interview: Interview) -> InterviewDetail:
    candidate = await session.get_one(Candidate, interview.candidate_id)
    job = await session.get_one(Job, interview.job_id)
    template_name = await session.scalar(
        select(InterviewTemplateVersion.name).where(
            InterviewTemplateVersion.template_id == interview.template_id,
            InterviewTemplateVersion.version == interview.template_version,
        )
    )
    template = await session.get(InterviewTemplate, interview.template_id)
    reviewers = (
        await session.scalars(
            select(User)
            .join(InterviewReviewer, InterviewReviewer.user_id == User.id)
            .where(InterviewReviewer.interview_id == interview.id)
            .order_by(User.name)
        )
    ).all()
    events = (
        await session.scalars(
            select(InterviewEvent)
            .where(InterviewEvent.interview_id == interview.id)
            .order_by(InterviewEvent.created_at, InterviewEvent.id)
        )
    ).all()
    sent = (
        await session.scalars(
            select(Invitation)
            .where(Invitation.interview_id == interview.id)
            .order_by(Invitation.created_at, Invitation.id)
        )
    ).all()
    deliveries = await session.scalars(
        select(MailDelivery).where(
            MailDelivery.id.in_([item.delivery_id for item in sent if item.delivery_id])
        )
    )
    return InterviewDetail(
        interview=interview,
        candidate=candidate,
        job=job,
        template_name=(template.name if template else None) or str(template_name or ""),
        reviewers=list(reviewers),
        events=list(events),
        invitations=list(sent),
        deliveries={row.id: row for row in deliveries},
    )


# Changing


def _reason(value: str | None, *, required: bool) -> str | None:
    reason = (value or "").strip()[:REASON_MAX] or None
    if required and reason is None:
        raise Invalid("reason-required", "Say why", field="reason")
    return reason


async def reschedule(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    starts_at: datetime,
    expires_at: datetime,
    *,
    reason: str | None,
    settings: IdentitySettings,
    now: datetime | None = None,
) -> Interview:
    """A new window. An invited (or expired) interview is invited again with it; a scheduled
    one just takes it. The reminders start over. An expired interview that was never invited
    gets its first invitation, not a "new window" email."""
    moment = now or _now()
    if interview.status not in ("scheduled", "invited", "expired"):
        raise Conflict(
            "not-reschedulable", "Only an interview that hasn't started can be rescheduled"
        )
    check_window(starts_at, expires_at, interview.duration_minutes, now=moment)
    # The recruiter's word replaces the candidate's choice, made or not.
    await booking.release(session, interview)
    if interview.status == "expired":
        await _require_open_application(session, interview)
        await _require_approval(session, interview)
        # The candidate may have been given another interview since this one expired.
        other = await session.scalar(
            select(Interview.id).where(
                Interview.application_id == interview.application_id,
                Interview.id != interview.id,
                Interview.status.in_(ACTIVE_STATUSES),
            )
        )
        if other is not None:
            raise Conflict(
                "already-assigned", "This candidate already has another interview for this job"
            )
    note = _reason(reason, required=False)
    previous = {
        "starts_at": interview.starts_at.isoformat(),
        "expires_at": interview.expires_at.isoformat(),
    }
    interview.starts_at = starts_at
    interview.expires_at = expires_at
    interview.reschedule_count += 1
    interview.calendar_sequence += 1
    interview.start_reminder_sent_at = None
    interview.expiry_reminder_sent_at = None
    if interview.status == "expired":
        interview.ended_at = None
    details = {
        "previous": previous,
        "starts_at": starts_at.isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    if interview.status == "scheduled":
        await record_event(
            session,
            interview,
            "rescheduled",
            By.user(actor),
            from_status="scheduled",
            reason=note,
            details=details,
        )
    else:
        never_invited = interview.invited_at is None
        await invitations.send(
            session,
            interview,
            "invitation" if never_invited else "reschedule",
            settings=settings,
            now=moment,
            sent_by=actor.user_id,
            reason=note,
        )
        await transition(
            session,
            interview,
            "invited",
            "rescheduled",
            By.user(actor),
            reason=note,
            details=details,
            now=moment,
        )
        await stage_for_interview(session, interview, actor_id=actor.user_id)
    await session.flush()
    await announce_scheduled(session, interview)
    return interview


async def stage_for_interview(
    session: AsyncSession, interview: Interview, *, actor_id: UUID | None
) -> None:
    """An invited candidate's application is at the `interview` stage."""
    application = await session.get_one(Application, interview.application_id)
    if application.stage not in ("interview", "interviewed"):
        await record_stage(
            session, application, "interview", "interview_invited", actor_id=actor_id
        )


async def back_to_shortlist(
    session: AsyncSession,
    interview: Interview,
    action: str,
    *,
    actor_id: UUID | None,
    reason: str | None = None,
) -> None:
    """A cancelled or expired interview returns its candidate to the shortlist, unless another
    interview for the application has moved them on since."""
    application = await session.get_one(Application, interview.application_id)
    other = await session.scalar(
        select(Interview.id).where(
            Interview.application_id == interview.application_id,
            Interview.id != interview.id,
            Interview.status.in_(ACTIVE_STATUSES),
        )
    )
    if application.stage == "interview" and other is None:
        await record_stage(
            session, application, "shortlisted", action, actor_id=actor_id, reason=reason
        )


async def cancel(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    *,
    reason: str | None,
    settings: IdentitySettings,
    now: datetime | None = None,
) -> Interview:
    """Cancels an interview that hasn't started; an invited candidate is told. Their
    application goes back to `shortlisted`."""
    moment = now or _now()
    note = _reason(reason, required=True)
    if interview.status not in ("scheduled", "invited"):
        raise Conflict("not-cancellable", "Only an interview that hasn't started can be cancelled")
    was_invited = interview.status == "invited"
    interview.cancel_reason = note
    interview.calendar_sequence += 1
    await booking.release(session, interview, keep_page=True)
    await transition(
        session, interview, "cancelled", "cancelled", By.user(actor), reason=note, now=moment
    )
    if was_invited:
        candidate = await session.get_one(Candidate, interview.candidate_id)
        # Without an address (removed since) there's no one to tell; the cancel still stands.
        if candidate.email:
            await invitations.send(
                session,
                interview,
                "cancellation",
                settings=settings,
                now=moment,
                sent_by=actor.user_id,
                reason=note,
            )
    await back_to_shortlist(
        session, interview, "interview_cancelled", actor_id=actor.user_id, reason=note
    )
    await session.flush()
    return interview


async def set_reviewers(
    session: AsyncSession, actor: Actor, interview: Interview, reviewer_ids: Sequence[UUID]
) -> list[UUID]:
    ids = await _reviewers(session, reviewer_ids)
    current = set(
        (
            await session.scalars(
                select(InterviewReviewer.user_id).where(
                    InterviewReviewer.interview_id == interview.id
                )
            )
        ).all()
    )
    if current == set(ids):
        return ids
    await session.execute(
        delete(InterviewReviewer).where(
            InterviewReviewer.interview_id == interview.id,
            InterviewReviewer.user_id.not_in(ids)
            if ids
            else InterviewReviewer.user_id.is_not(None),
        )
    )
    await _set_reviewers(session, actor, interview, [user for user in ids if user not in current])
    await record(
        session,
        actor,
        "interview.reviewers.changed",
        "interview",
        interview.id,
        details={
            "added": sorted(str(user) for user in set(ids) - current),
            "removed": sorted(str(user) for user in current - set(ids)),
        },
    )
    return ids
