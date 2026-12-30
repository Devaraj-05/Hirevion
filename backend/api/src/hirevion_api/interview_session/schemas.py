"""Bodies and answers of the interview-session routes (`docs/api/contracts/interview-session.md`)
and of the recruiter's views of an interview's transcript, accommodations and briefing."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from hirevion_api.identity_check import IdentityAsked
from hirevion_api.interviews.schemas import InterviewLanguage

CheckStatus = Literal["pass", "warn", "fail", "skipped"]
Voice = Literal["listening", "thinking", "speaking", "waiting", "paused", "ended", "error"]
WorkspaceKind = Literal["none", "code"]


# Before the interview


class NoticeItem(BaseModel):
    purpose: str
    group: str = Field(description="The purpose it is collected for: a `key` in `groups`.")
    text: str
    required: bool = Field(
        description="False when the candidate may refuse it and still take the interview."
    )


class NoticeGroup(BaseModel):
    key: Literal["hold", "fair", "record"]
    title: str
    text: str


class PolicyText(BaseModel):
    key: str
    title: str
    version: str
    body: str = Field(description="Markdown, without the title.")


class Notice(BaseModel):
    version: str
    groups: list[NoticeGroup]
    items: list[NoticeItem]
    rights: list[str] = Field(description="What they can do about their data, and whom to ask.")
    policies: list[PolicyText] = Field(
        description="The policies to link beside the choices, as they are now, in the interview's "
        "language: the app shows them itself, and the consent keeps these versions."
    )
    declined: list[str] = Field(description="What they refused when they last answered.")


class AccommodationsSummary(BaseModel):
    requested: list[str]
    approved: list[str]


class KeptDays(BaseModel):
    """How long the organisation keeps this interview's data (ADR-0056), in days."""

    recordings: int
    report: int


class BriefingLanguage(BaseModel):
    """A language an interview can be held in, with its name in that language itself."""

    code: InterviewLanguage
    name: str
    own_name: str


class BriefingLanguageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: InterviewLanguage


class BriefingResponse(BaseModel):
    instructions: list[str]
    mandatory_checks: list[str]
    notice: Notice
    accommodations: AccommodationsSummary
    third_eye: Literal["off", "optional", "required"]
    language: BriefingLanguage
    """The language the interview is held in (ADR-0161)."""
    language_choices: list[BriefingLanguage] = Field(
        default_factory=list,
        description="The languages the candidate may still choose from; empty when the recruiter "
        "didn't allow it, or the interview has started.",
    )
    duration_minutes: int
    support_email: str | None = None
    kept_days: KeptDays
    identity_check: IdentityAsked
    # The blocked and allowed app rules (proctoring.md's `app_rules`), or null when the
    # interview doesn't check running apps.
    app_rules: dict[str, Any] | None = None
    open_apps: Literal["close", "allow"] = Field(
        "close",
        description="Whether Start waits until the running apps are closed (`close`), or may go "
        "on with them open (`allow`, a test server; never in production). C8-29, ADR-0088.",
    )


class CheckItem(BaseModel):
    check: str = Field(max_length=40)
    status: CheckStatus
    value: str | None = Field(None, max_length=500)
    detail: str | None = Field(None, max_length=500)


class SystemCheckBody(BaseModel):
    app_version: str = Field(max_length=40)
    os: str = Field(max_length=200)
    results: list[CheckItem] = Field(max_length=30)


class SystemCheckResponse(BaseModel):
    id: UUID
    passed: bool
    failed_mandatory: list[str]


class AppChallenge(BaseModel):
    nonce: str = Field(description="To be signed by the app within three minutes, once.")


class AppCheckBody(BaseModel):
    statement: str = Field(
        max_length=4000,
        description="A compact JWS of type `hv-app-check+jwt`, signed with the device's DPoP key.",
    )


class AppCheckResponse(BaseModel):
    outcome: Literal["verified", "outdated", "unknown_build", "altered"]
    reasons: list[str]
    may_start: bool = Field(description="Whether this server lets this copy of the app begin.")
    minimum_version: str | None = Field(None, description="Set with `outdated`.")
    download_url: str | None = Field(None, description="Where to get the app; not with `verified`.")


class ConsentItem(BaseModel):
    purpose: str = Field(max_length=40)
    accepted: bool


class ConsentBody(BaseModel):
    notice_version: str = Field(max_length=20)
    items: list[ConsentItem] = Field(max_length=20)


class ConsentResponse(BaseModel):
    id: UUID
    complete: bool
    missing: list[str]


class AccommodationBody(BaseModel):
    kinds: list[str] = Field(min_length=1, max_length=6)
    note: str | None = Field(None, max_length=2000)


class AccommodationCreated(BaseModel):
    id: UUID
    status: Literal["requested", "approved", "declined"]


# The interview


class StartBody(BaseModel):
    """Both ids are needed at the first start; a resume may leave them out (C8-9)."""

    system_check_id: UUID | None = None
    consent_id: UUID | None = None


class QuestionState(BaseModel):
    id: UUID
    index: int
    text: str
    type: str
    time_limit_seconds: int | None
    workspace: WorkspaceKind
    languages: list[str]


class SessionState(BaseModel):
    status: str
    started_at: datetime | None
    deadline_at: datetime | None
    remaining_seconds: int
    third_eye: Literal["off", "optional", "required"]
    records: list[Literal["screen", "camera", "mic"]] = Field(
        description="What this interview records, after what the candidate refused: the desktop "
        "starts no other recorder (ADR-0128)."
    )
    identity_stills: bool = Field(
        False,
        description="The desktop sends three stills of the candidate, for the person who compares "
        "them with the photo (ADR-0162).",
    )
    workspace: WorkspaceKind
    question: QuestionState | None = Field(
        None, description="The open question; the agent asks it and hears the answer."
    )
    voice: Voice
    stage: str = Field(description="PRD §35's stage.")
    message: str | None = Field(
        None, description="What the AI said last (its acknowledgement and the question)."
    )
    notice: dict[str, Any] | None = None
    waiting_until: datetime | None = Field(
        None,
        description="The interview waits for a person's help, its clock stopped, until then at "
        "most (ADR-0116).",
    )
    interviewer_away: bool = Field(
        False,
        description="No interviewer has come yet, or the one before crashed. The clock stands "
        "still until one does (ADR-0166).",
    )


class StartResponse(BaseModel):
    livekit_url: str
    room: str
    participant_identity: str
    participant_token: str
    token_expires_at: datetime
    state: SessionState


class StateResponse(BaseModel):
    state: SessionState


class WorkspaceBody(BaseModel):
    question_id: UUID
    kind: Literal["code"] = "code"
    language: str | None = Field(None, max_length=20)
    content: str = Field(max_length=300_000)


class CompleteBody(BaseModel):
    reason: Literal["finished", "candidate_ended"]


class CompleteResponse(BaseModel):
    status: str


# The recruiter's views


class TranscriptSegmentResponse(BaseModel):
    seq: int
    speaker: Literal["ai", "candidate"]
    text: str
    start_ms: int
    end_ms: int
    question_id: UUID | None
    confidence: float | None


class IntegritySign(BaseModel):
    signal: str
    detail: str


class AnswerIntegrity(BaseModel):
    """Why an answer may have been written or read out (ADR-0109): for a person to look at. It is
    never proof, and no score uses it."""

    level: Literal["note", "review"] = Field(
        description="`review`: several signs together. `note`: one weak sign, only worth knowing."
    )
    reasons: list[IntegritySign]


class AnswerResponse(BaseModel):
    mode: Literal["voice", "text"] = Field(
        description="`text` is a coding question's code (and typed answers before ADR-0104)."
    )
    text: str
    late: bool
    flags: list[str]
    integrity: AnswerIntegrity | None = None
    created_at: datetime


class TranscriptQuestion(BaseModel):
    id: UUID
    position: int
    kind: str
    stage: str
    skill: str | None
    difficulty: str | None
    type: str | None
    text: str
    source: str
    source_ref: dict[str, Any] = Field(description="Where it came from (PRD §36).")
    parent_id: UUID | None
    status: str
    asked_at: datetime
    answers: list[AnswerResponse]


class CoverageItem(BaseModel):
    skill: str
    required: bool
    covered: bool
    asked: int
    answered: int
    planned: int


class ArtifactLink(BaseModel):
    kind: Literal["json", "vtt", "txt"]
    url: str
    bytes: int
    sha256: str


class CandidateQuestionResponse(BaseModel):
    """Something the candidate asked that the interviewer couldn't answer from the FAQ: they were
    told the hiring team would get it."""

    id: UUID
    text: str
    asked_at: datetime
    status: Literal["open", "answered", "closed"]
    answer: str | None
    """What the candidate was told, once someone has replied."""
    handled_by_name: str | None = None
    handled_at: datetime | None = None


class CandidateQuestionBody(BaseModel):
    """What was done about a question the candidate asked."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["open", "answered", "closed"] = Field(
        description="`answered`: the candidate was told `answer`. `closed`: no reply was needed. "
        "`open`: it still needs one."
    )
    answer: str | None = Field(None, max_length=2000)


class TranscriptResponse(BaseModel):
    interview_id: UUID
    status: str
    ended_reason: str | None = Field(
        default=None, description="Why it ended, once it has: the same words as the interview's."
    )
    stage: str | None
    transcript_status: Literal["none", "pending", "ready", "failed"]
    coverage: list[CoverageItem]
    questions: list[TranscriptQuestion]
    segments: list[TranscriptSegmentResponse]
    candidate_questions: list[CandidateQuestionResponse] = Field(default_factory=list)
    artifacts: list[ArtifactLink]


class AccommodationResponse(BaseModel):
    id: UUID
    kinds: list[str]
    note: str
    status: Literal["requested", "approved", "declined"]
    approved_kinds: list[str]
    decision_note: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    created_at: datetime


class AccommodationDecision(BaseModel):
    approved: list[str] = Field(
        max_length=6, description="The kinds to approve; none declines the request."
    )
    note: str | None = Field(None, max_length=2000)


class FaqItem(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    answer: str = Field(min_length=1, max_length=2000)


class InterviewBriefingSettings(BaseModel):
    instructions: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="What candidates are told before the interview; empty uses the defaults.",
    )
    faq: list[FaqItem] = Field(
        default_factory=list,
        max_length=50,
        description="The only source the AI answers candidates' final questions from.",
    )
