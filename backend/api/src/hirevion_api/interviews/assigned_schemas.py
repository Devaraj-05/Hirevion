"""Request and response bodies for interviews (PRD §24, §25): assignment, the list and detail,
invitations, rescheduling, cancelling and reviewers."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from hirevion_api.interviews.schemas import CodingLanguage, _python
from hirevion_api.review.schemas import HiringStatus

InterviewStatus = Literal[
    "scheduled",
    "invited",
    "in_progress",
    "interrupted",
    "completed",
    "evaluating",
    "evaluated",
    "expired",
    "cancelled",
    "abandoned",
]
StatusGroup = Literal["upcoming", "live", "completed", "finished", "awaiting"]


class CodingChoiceBody(BaseModel):
    """The coding question, decided when scheduling (C8-11): it replaces the template's."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    languages: list[CodingLanguage] = Field(default_factory=_python, min_length=1)
    minutes: int = Field(20, ge=5, le=45)
    difficulty: Literal["easy", "medium", "hard"] = "medium"


class AssignBody(BaseModel):
    """The window and template every chosen candidate's interview uses."""

    model_config = ConfigDict(extra="forbid")

    starts_at: AwareDatetime
    expires_at: AwareDatetime
    template_id: UUID | None = Field(
        None,
        description="None: each job's own interview template (PRD §11), or the organisation's "
        "standard one when the job has none.",
    )
    template_version: int | None = Field(
        None, ge=1, description="None: the template's current version."
    )
    timezone: str | None = Field(
        None, max_length=64, description="For the invitation's times; the organisation's default."
    )
    reviewer_ids: list[UUID] = Field(default_factory=list, max_length=10)
    invite: bool = Field(True, description="Send the invitation now (otherwise it's scheduled).")
    coding: CodingChoiceBody | None = Field(
        None, description="The coding question as the recruiter sets it; None: the template's."
    )
    duration_minutes: int | None = Field(
        None, ge=15, le=90, description="The interview's length; None: the template's."
    )


class InterviewCreate(AssignBody):
    application_id: UUID


class BulkInterviewCreate(AssignBody):
    application_ids: list[UUID] = Field(min_length=1, max_length=200)


class PersonRef(BaseModel):
    id: UUID
    name: str


class InterviewSummary(BaseModel):
    id: UUID
    reference: str
    """IV-0042."""
    status: InterviewStatus
    candidate: PersonRef
    candidate_email: str | None
    job_id: UUID
    job_title: str
    application_id: UUID
    template_id: UUID
    template_version: int
    starts_at: datetime
    expires_at: datetime
    timezone: str
    duration_minutes: int
    proctoring_level: str
    third_eye: str
    created_at: datetime
    updated_at: datetime
    hiring_status: HiringStatus | None = None
    """Where the candidate stands for the job (PRD §72); null for a reader without
    `candidates.view`."""
    result_choices: list[HiringStatus] = Field(default_factory=list)
    """The results this reader may give now (C8-26), in the order selected, rejected, on_hold,
    additional_review; each takes a reason. Selected needs a finished interview and
    `hiring.decide`; empty without `candidates.manage`."""
    overall_score: float | None = None
    """The AI's overall score, 0 to 10, from the latest evaluation that finished; null before
    one, or for a reader without `reports.interview.view`. The AI makes no hiring call (PRD §6)."""
    started_at: datetime | None = None
    """When the candidate started; null before (C8-27, moved up from the detail)."""
    ended_at: datetime | None = None


class InterviewEventResponse(BaseModel):
    id: UUID
    action: str
    from_status: InterviewStatus | None
    to_status: InterviewStatus
    reason: str | None
    actor_type: Literal["user", "candidate", "system", "agent"]
    actor_id: str | None
    details: dict[str, Any]
    created_at: datetime


class InvitationResponse(BaseModel):
    id: UUID
    kind: Literal["invitation", "reminder", "reschedule", "cancellation"]
    sent_to: str
    locale: str
    contents: dict[str, Any]
    created_at: datetime


class InterviewResponse(InterviewSummary):
    template_name: str
    policy: dict[str, Any]
    questions: list[dict[str, Any]]
    reviewers: list[PersonRef]
    events: list[InterviewEventResponse]
    invitations: list[InvitationResponse]
    invited_at: datetime | None
    completed_at: datetime | None
    cancel_reason: str | None
    reschedule_count: int


class SkippedApplication(BaseModel):
    application_id: UUID
    code: str
    reason: str


class BulkInterviewResult(BaseModel):
    created: list[InterviewSummary]
    skipped: list[SkippedApplication]


class RescheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    starts_at: AwareDatetime
    expires_at: AwareDatetime
    reason: str | None = Field(None, max_length=1000)


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)


class ReviewersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_ids: list[UUID] = Field(max_length=10)


class DashboardSummary(BaseModel):
    """PRD §10's figures, counted under the page's filters (`hirevion_core.dashboard` says how).
    A figure is null when the reader may not read what it counts (the page shows "no data yet")."""

    open_jobs: int | None = None
    active_candidates: int | None = None
    """People with at least one application that is not decided."""
    screened: int | None = None
    shortlisted: int | None = None
    in_pipeline: int | None = None
    """The undecided applications, one by one (the Hiring Pipeline's total)."""
    interviews_scheduled: int
    live_interviews: int
    completed_interviews: int
    pending_reviews: int
    """Interviews that have ended and wait for a person to decide."""
    proctoring_alerts: int | None = None
    """WARNING and CRITICAL proctoring events of those interviews that no one has reviewed."""
    selected: int | None = None
    """Candidates selected after one of the counted interviews (C8-26), each once."""
    rejected: int | None = None
    """Candidates rejected with one of the counted interviews (C8-26), each once; a rejection
    before any interview isn't an interview's result."""


class PlannedQuestionBody(BaseModel):
    """One prepared question (C8-10), as recruiters read it."""

    skill: str
    difficulty: str
    type: str
    text: str
    concept: str | None
    source: Literal["library", "generated", "resume"]
    """`library` (approved), `generated` (the AI, from the job) or `resume` (quoting it)."""
    quote: str | None
    """For a resume question: the resume line it comes from."""


class QuestionPlanResponse(BaseModel):
    status: Literal["pending", "ready", "failed"]
    version: int
    questions: list[PlannedQuestionBody]
