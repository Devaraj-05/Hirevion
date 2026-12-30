from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

QUESTION_CATEGORIES = ("technical", "coding", "system_design", "resume_based", "custom")
# PRD §22's eight types.
QUESTION_TYPES = (
    "technical",
    "conceptual",
    "scenario",
    "system_design",
    "coding",
    "resume_based",
    "project_based",
    "problem_solving",
)
QUESTION_STATUSES = ("draft", "approved", "archived")
DIFFICULTIES = ("easy", "medium", "hard")
PROCTORING_LEVELS = ("off", "basic", "standard", "strict")
THIRD_EYE_MODES = ("off", "optional", "required")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Question(IdMixin, TenantMixin, TimestampMixin, Base):
    """A library question (PRD §22): a stable identity whose content lives in immutable
    versions. Only approved questions can be used by templates and interviews."""

    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        CheckConstraint(_in("category", QUESTION_CATEGORIES), name="category"),
        CheckConstraint(_in("status", QUESTION_STATUSES), name="status"),
        CheckConstraint(_in("source", ("manual", "ai")), name="source"),
    )

    category: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    source: Mapped[str] = mapped_column(Text, server_default="manual")
    current_version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))
    created_by: Mapped[UUID | None]
    approved_by: Mapped[UUID | None]
    approved_at: Mapped[datetime | None]
    # The version a person approved: templates may pin it or a later one, not an earlier one.
    approved_version: Mapped[int | None] = mapped_column(Integer)


class QuestionVersion(Base):
    """One version of a question: every §22 field. Never changed once written."""

    __tablename__ = "question_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "question_id"],
            ["questions.organization_id", "questions.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("difficulty", DIFFICULTIES), name="difficulty"),
        CheckConstraint(_in("type", QUESTION_TYPES), name="type"),
        Index(
            "ix_question_versions_text_trgm",
            "text",
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    question_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    skill_name: Mapped[str] = mapped_column(Text)
    skill_id: Mapped[UUID | None] = mapped_column(ForeignKey("skills.id"))
    topic: Mapped[str | None] = mapped_column(Text)
    difficulty: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    expected_concepts: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    rubric: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    time_limit_seconds: Mapped[int | None] = mapped_column(Integer)
    follow_up_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    coding: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    generation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class InterviewTemplate(IdMixin, TenantMixin, TimestampMixin, Base):
    """A reusable interview design (PRD §21). Interviews pin a version (PRD §80)."""

    __tablename__ = "interview_templates"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index(
            "uq_interview_templates_organization_id_name",
            "organization_id",
            sql_text("lower(name)"),
            unique=True,
        ),
        CheckConstraint(_in("status", ("active", "archived")), name="status"),
    )

    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(Text, server_default="active")
    current_version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))
    created_by: Mapped[UUID | None]


class InterviewTemplateVersion(Base):
    """One version of a template: every §21 field. Never changed once written."""

    __tablename__ = "interview_template_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "template_id"],
            ["interview_templates.organization_id", "interview_templates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("duration_minutes BETWEEN 15 AND 180", name="duration"),
        CheckConstraint("question_count BETWEEN 1 AND 50", name="count"),
        CheckConstraint(_in("proctoring_level", PROCTORING_LEVELS), name="proctoring"),
        CheckConstraint(_in("third_eye", THIRD_EYE_MODES), name="third_eye"),
        CheckConstraint("language ~ '^[a-z]{2,3}$'", name="language"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    template_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    question_count: Mapped[int] = mapped_column(Integer)
    skills: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    difficulty: Mapped[dict[str, int]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    question_types: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql_text("'{}'::text[]")
    )
    use_resume: Mapped[bool] = mapped_column(Boolean, server_default=true())
    use_jd: Mapped[bool] = mapped_column(Boolean, server_default=true())
    adaptive_follow_ups: Mapped[bool] = mapped_column(Boolean, server_default=true())
    coding: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    proctoring_level: Mapped[str] = mapped_column(Text, server_default="standard")
    third_eye: Mapped[str] = mapped_column(Text, server_default="optional")
    # The language its interviews are held in, and whether the candidate may ask for another one
    # before the start (ADR-0161).
    language: Mapped[str] = mapped_column(Text, server_default="en")
    language_choice: Mapped[bool] = mapped_column(Boolean, server_default=false())
    recording: Mapped[dict[str, bool]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    rubric: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    questions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OrganizationSettings(Base):
    """Per-organisation settings that aren't the profile: the interview defaults (SP-06), how
    candidates sign in (SP-07c) and the interview briefing (SP-09)."""

    __tablename__ = "organization_settings"

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    interview_defaults: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # How candidates sign in (SP-07c): `new_device_otp` asks for an emailed code on a new device.
    candidate_access: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # What candidates are told before an interview and the FAQ the AI answers from (SP-09):
    # `instructions` (PRD §30) and `faq` ([{question, answer}], PRD §35's final questions).
    interview_briefing: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # Which of PRD §99's five items candidates may be shown (SP-17): `items` maps an item's key to
    # a boolean. A recruiter still approves each release.
    candidate_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # Days each PRD §84 class is kept (D5-1); a missing class keeps its default.
    retention: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # The proctoring policy editor (D5-2): overrides of the default weights, and the
    # accommodations candidates may ask for.
    proctoring: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # AI settings the organisation keeps (D5-3): the budget share that warns administrators.
    ai: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # Branding (D5-4b): the name candidates see, the accent colour and the current logo's hash.
    branding: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # Sign-in security (D4-1): `mfa` is who must use two-step sign-in (`optional`, `admins`,
    # the default, or `everyone`).
    security: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # Coding (C9): `languages` are the ones the organisation allows, of
    # `models.coding.CODING_LANGUAGES`; missing means all of them.
    coding: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    # Whether candidates take a photo, or a photo and an ID, before the interview (ADR-0162):
    # `mode` (`off`, `photo`, `photo_and_id`) and `accept_aadhaar`.
    identity_check: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    # The rounds a new job starts with (ADR-0124): [{name, kind, instructions}].
    hiring_rounds: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql_text("'[]'::jsonb")
    )
    # The template scheduling uses when none is chosen and the job has none (C8-25): made on
    # first use from the interview defaults.
    standard_template_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("interview_templates.id", ondelete="SET NULL")
    )
    updated_by: Mapped[UUID | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
