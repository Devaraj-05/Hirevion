"""The interview while it happens (SP-09): what the candidate checked and agreed to before it,
the engine's checkpoint, every question asked and answer given, workspace snapshots, and the
two-sided transcript (PRD §29, §30, §34 to §43, §83, §89)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, TypedDict
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin
from hirevion_core.ids import uuid7

CHECK_STATUSES = ("pass", "warn", "fail", "skipped")
ACCOMMODATION_STATUSES = ("requested", "approved", "declined")
ANSWER_MODES = ("voice", "text")
QUESTION_KINDS = ("introduction", "main", "follow_up", "coding", "final")
QUESTION_SOURCES = ("pinned", "library", "generated", "resume", "follow_up", "faq", "system")
QUESTION_STATES = ("asked", "answered", "timed_out", "skipped")
ANSWER_QUALITIES = ("strong", "partial", "weak", "no_answer")
WORKSPACE_KINDS = ("code", "whiteboard")
SPEAKERS = ("ai", "candidate")
TRANSCRIPT_STATUSES = ("pending", "ready", "failed")
CANDIDATE_QUESTION_STATUSES = ("open", "answered", "closed")
"""`open`: waiting for a person. `answered`: someone wrote the answer. `closed`: dealt with in
another way (on the phone, or it needed nothing)."""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _interview_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "interview_id"],
        ["interviews.organization_id", "interviews.id"],
        ondelete="CASCADE",
    )


class SystemCheckResult(IdMixin, TenantMixin, Base):
    """One run of the desktop's system check (PRD §29), as reported. Never changed."""

    __tablename__ = "system_check_results"
    __table_args__ = (
        _interview_fk(),
        Index("ix_system_check_results_interview_id", "interview_id"),
    )

    interview_id: Mapped[UUID]
    app_version: Mapped[str] = mapped_column(Text)
    os: Mapped[str] = mapped_column(Text)
    results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    passed: Mapped[bool] = mapped_column(Boolean)
    failed_mandatory: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


CONSENT_KINDS = ("given", "withdrawn")
CONSENT_BASES = ("per_purpose", "combined")
CONSENT_CHANNELS = ("desktop", "portal", "browser")


class Consent(IdMixin, TenantMixin, Base):
    """The candidate's answer to each purpose of the notice they were shown (PRD §30, §83; Q149),
    with where it came from. Never changed: a new answer, or taking one back, is a new row, and
    the newest one is what holds."""

    __tablename__ = "consents"
    __table_args__ = (
        _interview_fk(),
        CheckConstraint(_in("kind", CONSENT_KINDS), name="kind"),
        CheckConstraint(_in("basis", CONSENT_BASES), name="basis"),
        CheckConstraint(_in("channel", CONSENT_CHANNELS), name="channel"),
        Index("ix_consents_interview_id", "interview_id"),
    )

    interview_id: Mapped[UUID]
    candidate_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text, server_default="given")
    basis: Mapped[str] = mapped_column(Text)
    """`per_purpose`: each was asked by itself. `combined`: one box for the whole notice, as it
    was until version 2026-12-23."""
    channel: Mapped[str] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(Text)
    policies: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    """The version of each policy that was linked where they answered."""
    effects: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    """What taking it back did: the files deleted, or why a person has to do it."""
    notice_version: Mapped[str] = mapped_column(Text)
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    complete: Mapped[bool] = mapped_column(Boolean)
    missing: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'::text[]"))
    ip: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Accommodation(IdMixin, TenantMixin, TimestampMixin, Base):
    """A candidate's request for adjustments, and the recruiter's decision on it."""

    __tablename__ = "accommodations"
    __table_args__ = (
        _interview_fk(),
        ForeignKeyConstraint(
            ["organization_id", "decided_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("status", ACCOMMODATION_STATUSES), name="status"),
        Index("ix_accommodations_interview_id", "interview_id"),
    )

    interview_id: Mapped[UUID]
    kinds: Mapped[list[str]] = mapped_column(ARRAY(Text))
    note: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text, server_default="requested")
    approved_kinds: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None]


class InterviewSession(TenantMixin, TimestampMixin, Base):
    """The engine's side of one interview: its checkpoint (`state`, written every turn with an
    optimistic `state_seq`), the clock, the room and the interruptions."""

    __tablename__ = "interview_sessions"
    __table_args__ = (
        _interview_fk(),
        CheckConstraint(_in("mode", ANSWER_MODES), name="mode"),
        CheckConstraint("paused_seconds >= 0", name="paused_seconds"),
        CheckConstraint("client IN ('app', 'browser')", name="client"),
    )

    interview_id: Mapped[UUID] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(Text, server_default="voice")
    room: Mapped[str] = mapped_column(Text)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    state_seq: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    started_at: Mapped[datetime]
    deadline_at: Mapped[datetime]
    paused_seconds: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    interruptions: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    reconnects: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    connected_at: Mapped[datetime | None]
    """The candidate's latest start or reconnect: an older "left the room" event is stale."""
    system_check_id: Mapped[UUID | None]
    consent_id: Mapped[UUID | None]
    agent_dispatch_id: Mapped[str | None] = mapped_column(Text)
    ended_at: Mapped[datetime | None]
    device_jkt: Mapped[str | None] = mapped_column(Text)
    """The thumbprint of the DPoP key that started the interview: under a `same_device` policy
    only that laptop may rejoin it (C8-9)."""
    client: Mapped[str] = mapped_column(Text, server_default="app")
    """What it was taken in: `app`, or `browser` as soon as any part of it was (ADR-0164)."""
    not_checked: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    """What nobody could look at because it was taken in a browser (`interviews/browser.py`),
    written by the server when it starts."""


PLAN_STATUSES = ("pending", "ready", "failed")


class PlanEdit(TypedDict):
    """One change a person made to a question plan, as kept in `InterviewQuestionPlan.edits`."""

    key: str
    """The item's `key`: before the change, or the new item's when it was added."""
    action: Literal["edited", "replaced", "removed", "added"]
    by: str
    """The user's id."""
    at: str
    """ISO 8601, UTC."""
    before: dict[str, Any] | None
    """The whole item as it was; None when added."""
    after: dict[str, Any] | None
    """The whole item as it became; None when removed."""


class InterviewQuestionPlan(TenantMixin, TimestampMixin, Base):
    """One interview's prepared questions (C8-10, ADR-0050): written by the worker from the job's
    required skills and the candidate's resume, at easy, medium and hard, checked to be distinct.
    `version` rises with each top-up and each edit; the conductor merges a newer one into the
    running pool.

    A recruiter may review it before the interview (C9): `items` is always what will be asked,
    `edits` is every change a person made to it, oldest first, and the approval names the version
    it was given to, so a plan changed since then (`version` is higher) shows as such."""

    __tablename__ = "interview_question_plans"
    __table_args__ = (
        _interview_fk(),
        ForeignKeyConstraint(
            ["organization_id", "approved_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(
            "num_nonnulls(approved_by, approved_at, approved_version) IN (0, 3)", name="approval"
        ),
        CheckConstraint("jsonb_typeof(edits) = 'array'", name="edits"),
        CheckConstraint(_in("status", PLAN_STATUSES), name="status"),
        CheckConstraint("version >= 0", name="version"),
    )

    interview_id: Mapped[UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    translations: Mapped[dict[str, dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    """People's own questions (the template's, the library's) in the language of an interview that
    isn't held in theirs, by `q:<id>:<version>` (ADR-0161)."""
    edits: Mapped[list[PlanEdit]] = mapped_column(JSONB, server_default=sql_text("'[]'::jsonb"))
    """Assign a new list to add one (`plan.edits = [*plan.edits, edit]`): a change made inside
    the list isn't noticed."""
    approved_by: Mapped[UUID | None]
    approved_at: Mapped[datetime | None]
    approved_version: Mapped[int | None] = mapped_column(Integer)


class InterviewQuestion(IdMixin, TenantMixin, Base):
    """A question as it was asked, in order, with where it came from (PRD §36): a library or
    pinned question's version, the resume evidence it quotes, or the rule that generated it."""

    __tablename__ = "interview_questions"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("interview_id", "position"),
        _interview_fk(),
        CheckConstraint(_in("kind", QUESTION_KINDS), name="kind"),
        CheckConstraint(_in("source", QUESTION_SOURCES), name="source"),
        CheckConstraint(_in("status", QUESTION_STATES), name="status"),
    )

    interview_id: Mapped[UUID]
    position: Mapped[int] = mapped_column(Integer)
    parent_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text)
    skill: Mapped[str | None] = mapped_column(Text)
    topic: Mapped[str | None] = mapped_column(Text)
    difficulty: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    source_ref: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    expected_concepts: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    time_limit_seconds: Mapped[int | None] = mapped_column(Integer)
    workspace: Mapped[str] = mapped_column(Text, server_default="none")
    languages: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    status: Mapped[str] = mapped_column(Text, server_default="asked")
    asked_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]


class InterviewAnswer(IdMixin, TenantMixin, Base):
    """What the candidate answered to one question, and the live analysis that steered the
    interview (PRD §38). SP-10's evaluation is kept apart from it."""

    __tablename__ = "interview_answers"
    __table_args__ = (
        _interview_fk(),
        ForeignKeyConstraint(
            ["organization_id", "question_id"],
            ["interview_questions.organization_id", "interview_questions.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("mode", ANSWER_MODES), name="mode"),
        CheckConstraint(f"quality IS NULL OR {_in('quality', ANSWER_QUALITIES)}", name="quality"),
        Index("ix_interview_answers_interview_id", "interview_id"),
        Index("ix_interview_answers_question_id", "question_id"),
    )

    interview_id: Mapped[UUID]
    question_id: Mapped[UUID]
    mode: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime]
    late: Mapped[bool] = mapped_column(Boolean, server_default=false())
    analysis: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    quality: Mapped[str | None] = mapped_column(Text)
    flags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'::text[]"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CandidateQuestion(IdMixin, TenantMixin, TimestampMixin, Base):
    """Something the candidate asked that the interviewer couldn't answer (C9), passed to the
    recruiter with what they did about it."""

    __tablename__ = "candidate_questions"
    __table_args__ = (
        _interview_fk(),
        ForeignKeyConstraint(
            ["organization_id", "handled_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint("length(btrim(text)) > 0", name="text"),
        CheckConstraint(_in("status", CANDIDATE_QUESTION_STATUSES), name="status"),
        CheckConstraint(
            "num_nonnulls(handled_by, handled_at) = CASE WHEN status = 'open' THEN 0 ELSE 2 END",
            name="handled",
        ),
        CheckConstraint(
            "status <> 'answered' OR length(btrim(coalesce(answer, ''))) > 0", name="answer"
        ),
        Index("ix_candidate_questions_interview_id", "interview_id", "asked_at"),
    )

    interview_id: Mapped[UUID]
    text: Mapped[str] = mapped_column(Text)
    asked_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(Text, server_default="open")
    answer: Mapped[str | None] = mapped_column(Text)
    handled_by: Mapped[UUID | None]
    handled_at: Mapped[datetime | None]


class WorkspaceSnapshot(IdMixin, TenantMixin, Base):
    """The code or whiteboard the candidate had for a question when the desktop sent it."""

    __tablename__ = "workspace_snapshots"
    __table_args__ = (
        _interview_fk(),
        ForeignKeyConstraint(
            ["organization_id", "question_id"],
            ["interview_questions.organization_id", "interview_questions.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("kind", WORKSPACE_KINDS), name="kind"),
        Index("ix_workspace_snapshots_interview_id", "interview_id"),
    )

    interview_id: Mapped[UUID]
    question_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Transcript(TenantMixin, TimestampMixin, Base):
    """The interview's transcript artifacts (JSON, VTT, TXT) once it has ended (PRD §43, §85)."""

    __tablename__ = "transcripts"
    __table_args__ = (
        _interview_fk(),
        CheckConstraint(_in("status", TRANSCRIPT_STATUSES), name="status"),
    )

    interview_id: Mapped[UUID] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    segment_count: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    artifacts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))


class TranscriptSegment(Base):
    """One utterance, by the AI or the candidate (PRD §41): partitioned by month on
    `occurred_at`, written in the turn's transaction and never changed."""

    __tablename__ = "transcript_segments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("speaker", SPEAKERS), name="speaker"),
        CheckConstraint("start_ms >= 0 AND end_ms >= start_ms", name="times"),
        Index("ix_transcript_segments_interview_id_seq", "interview_id", "seq"),
        {"postgresql_partition_by": "RANGE (occurred_at)"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    occurred_at: Mapped[datetime] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    interview_id: Mapped[UUID]
    seq: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    question_id: Mapped[UUID | None]
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
