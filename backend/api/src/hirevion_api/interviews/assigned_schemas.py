"""Request and response bodies for interviews (PRD §24, §25): assignment, the list and detail,
invitations, rescheduling, cancelling and reviewers."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from hirevion_api.evaluation.schemas import WithheldReason
from hirevion_api.interviews.booking_schemas import (
    BookingOffer,
    BookingState,
    CalendarLinksBody,
)
from hirevion_api.interviews.schemas import FollowUpRule, InterviewLanguage, _python
from hirevion_api.review.schemas import HiringStatus
from hirevion_core.models.coding import CODING_WEIGHT_MAX, CodingLanguage

DeliveryStatus = Literal["waiting", "sent", "delivered", "bounced", "failed", "skipped"]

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
EndedReason = Literal[
    "finished",
    "time_up",
    "candidate_ended",
    "candidate_unwell",
    "no_response",
    "left_early",
    "technical",
    "abandoned",
]
QuestionsApproval = Literal["not_needed", "waiting", "approved", "changed"]
QuestionReasonCode = Literal[
    "library",
    "job",
    "resume",
    "coding",
    "coding_background",
    "stand_in",
    "top_up",
    "recruiter",
    "pinned",
]


class CodingChoiceBody(BaseModel):
    """The coding question, decided when scheduling (C8-11): it replaces the template's."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    languages: list[CodingLanguage] = Field(default_factory=_python, min_length=1)
    minutes: int = Field(20, ge=5, le=45)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    weight: int | None = Field(
        None,
        ge=0,
        le=CODING_WEIGHT_MAX,
        description="How much it counts in the result, in percent; null: the template's, or the "
        "organisation's default.",
    )
    run_examples: bool = Field(
        True, description="Whether the candidate may run their code on the question's examples."
    )


class AssignBody(BaseModel):
    """The window and template every chosen candidate's interview uses."""

    model_config = ConfigDict(extra="forbid")

    starts_at: AwareDatetime | None = None
    expires_at: AwareDatetime | None = None
    booking: BookingOffer | None = Field(
        None,
        description="Instead of a window: times the candidates choose from (ADR-0122). Each has "
        "until the last of them, and is emailed what they chose.",
    )
    booking_page_id: UUID | None = Field(
        None, description="Instead of a window: the job's times that are offered already."
    )
    template_id: UUID | None = Field(
        None,
        description="None: the template of the round the candidate is in, else the job's own (PRD "
        "§11), or the organisation's standard one when there is none.",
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
    language: InterviewLanguage | None = Field(
        None, description="The language it is held in (ADR-0161); None: the template's."
    )
    language_choice: bool | None = Field(
        None,
        description="Whether the candidate may ask for another language before the start; None: "
        "the template's.",
    )
    browser: bool | None = Field(
        None,
        description="Whether it may be taken in a browser instead of the Windows app (ADR-0164). "
        "Refused where the organisation doesn't offer it; None: the app only.",
    )

    @model_validator(mode="after")
    def _one_way(self) -> AssignBody:
        """A window, new times or the times offered already: exactly one of the three."""
        window = self.starts_at is not None or self.expires_at is not None
        if window and (self.starts_at is None or self.expires_at is None):
            raise ValueError("give both ends of the window")
        ways = [window, self.booking is not None, self.booking_page_id is not None]
        if sum(ways) != 1:
            raise ValueError("give a window, times to choose from or a page of them")
        return self


class LanguageBody(BaseModel):
    """The language an interview that hasn't started is held in from now on (ADR-0161)."""

    model_config = ConfigDict(extra="forbid")

    language: InterviewLanguage


class BrowserBody(BaseModel):
    """Whether an interview that hasn't started may be taken in a browser (ADR-0164)."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool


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
    language: InterviewLanguage
    """The language it is held in (ADR-0161)."""
    language_choice: bool
    """Whether the candidate may still ask for another one."""
    browser: bool
    """Whether it may be taken in a browser instead of the Windows app (ADR-0164)."""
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
    """The overall score, 0 to 10, as the interview's own page shows it: the AI's, or what a
    person changed it to. A repeated evaluation doesn't change it. Null before the evaluation, or
    for a reader without `reports.interview.view`. The AI makes no hiring call (PRD §6)."""
    withheld_reason: WithheldReason | None = None
    """Why an evaluated interview has no overall score (ADR-0107). Show "not enough to score": the
    score isn't 0, and a list sorts it apart from the scored ones."""
    score_hidden: bool = False
    """This reader is scoring the interview blind, so its score is left out until they submit
    (ADR-0107)."""
    started_at: datetime | None = None
    """When the candidate started; null before (C8-27, moved up from the detail)."""
    ended_at: datetime | None = None
    ended_reason: EndedReason | None = None
    """Why an interview that was held ended; null before, or when nothing was recorded."""
    booking: BookingState | None = None
    """The candidate's own choice of time (ADR-0122); null for an interview with a window."""
    calendar: CalendarLinksBody | None = None
    """Links that add an interview still to come to the reader's calendar; null while its time
    isn't known, and once it has started."""
    questions_approval: QuestionsApproval = "not_needed"
    """Whether a recruiter approved the prepared questions (Q64). `waiting` when the organisation
    asks for it and nobody has; `changed` when they were edited after."""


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
    kind: Literal["invitation", "reminder", "reschedule", "cancellation", "booking"]
    sent_to: str
    locale: str
    contents: dict[str, Any]
    created_at: datetime
    delivery_status: DeliveryStatus | None
    """What became of the email; none for one sent before that was kept (ADR-0121)."""
    delivery_detail: str | None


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
    reviewing_only: bool
    """The reader was asked to review it, and its job isn't theirs: they read it and give their
    own scores and notes, and every other change is refused as `interview-not-found`."""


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


class QuestionReason(BaseModel):
    code: QuestionReasonCode
    message: str


class QuestionWarning(BaseModel):
    """What the quality gate says about a person's wording: advice, not a refusal."""

    code: str
    message: str


class PlannedQuestionBody(BaseModel):
    """One question of the interview (C8-10, C9), as recruiters read and change it."""

    key: str
    """Its id in this plan, for changing it."""
    skill: str
    difficulty: str
    type: str
    text: str
    concept: str | None
    source: Literal["library", "generated", "resume", "recruiter"]
    """`library` (approved), `generated` (the AI, from the job), `resume` (quoting it) or
    `recruiter` (a person wrote it for this interview)."""
    reason: QuestionReason
    """Why it is in the interview."""
    quote: str | None
    """For a resume question: the resume line it comes from."""
    original: str | None = None
    """What `quote` translates, for a resume in another language (ADR-0136)."""
    expected_concepts: list[str]
    """What a strong answer covers."""
    follow_ups: list[FollowUpRule]
    """What the interviewer may ask next, by how the answer went."""
    languages: list[str]
    """For a coding question: the languages it is offered in."""
    checked: Literal["full", "rules"] | None
    """How it passed the quality gate: the rules and the AI critic, or the rules alone; null for
    an approved library question and the fixed ones."""
    warnings: list[QuestionWarning]
    edited: bool
    added: bool


class QuestionPlanResponse(BaseModel):
    """An interview's questions. The interviewer asks the pinned ones first, then moves between
    the levels with the answers; within a skill and level it follows the order here."""

    status: Literal["pending", "ready", "failed"]
    version: int
    """Rises with every change: send it back when changing something."""
    questions: list[PlannedQuestionBody]
    pinned: list[PlannedQuestionBody]
    """The template's own questions, always asked: change them in the template."""
    skills: list[str]
    """The skills a question may be about."""
    approval: QuestionsApproval
    approved_by: PersonRef | None
    approved_at: datetime | None
    invitation_waits: bool
    """The invitation is sent when the questions are approved."""
    can_edit: bool
    """Whether this reader may change the questions now."""


class FollowUpsBody(BaseModel):
    """The follow-up for each kind of answer; empty for none."""

    model_config = ConfigDict(extra="forbid")

    strong: str = Field(default="", max_length=500)
    partial: str = Field(default="", max_length=500)
    weak: str = Field(default="", max_length=500)


Concepts = list[Annotated[str, Field(max_length=200)]]
PlanVersion = Annotated[int, Field(ge=1, description="The plan version being changed.")]


class QuestionEditBody(BaseModel):
    """What to change; a part left out stays."""

    model_config = ConfigDict(extra="forbid")

    version: PlanVersion
    text: str | None = Field(None, min_length=1, max_length=4000)
    expected_concepts: Concepts | None = Field(None, max_length=20)
    follow_ups: FollowUpsBody | None = None


class QuestionReplaceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: PlanVersion
    library_question_id: UUID | None = Field(
        None,
        description="An approved library question; null: the AI writes one of the same skill and "
        "level.",
    )


class QuestionAddBody(BaseModel):
    """A question of the recruiter's own (skill, difficulty and text), or one of the library's."""

    model_config = ConfigDict(extra="forbid")

    version: PlanVersion
    library_question_id: UUID | None = None
    skill: str | None = Field(None, max_length=100)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    type: Literal["technical", "conceptual", "scenario", "problem_solving", "system_design"] = (
        "technical"
    )
    text: str | None = Field(None, max_length=1000)
    expected_concepts: Concepts = Field(default_factory=list, max_length=20)
    follow_ups: FollowUpsBody = FollowUpsBody()

    @model_validator(mode="after")
    def _one_or_the_other(self) -> QuestionAddBody:
        if self.library_question_id is None and not (self.skill and self.text):
            raise ValueError("give a library question, or a skill and the question's text")
        return self


class QuestionOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: PlanVersion
    skill: str = Field(max_length=100)
    keys: list[Annotated[str, Field(max_length=100)]] = Field(
        min_length=1, max_length=100, description="Every question of the skill, in the new order."
    )


class QuestionApprovalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: PlanVersion
