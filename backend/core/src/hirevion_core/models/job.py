from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

JOB_STATUSES = ("draft", "open", "paused", "closed", "archived")
WORK_MODELS = ("onsite", "hybrid", "remote")
EMPLOYMENT_TYPES = ("full_time", "part_time", "contract", "internship", "temporary")
SKILL_IMPORTANCE = ("required", "preferred", "optional")
# The job criteria profile (C8-35, ADR-0093).
SKILL_KINDS = ("technical", "soft")
MIN_EVIDENCE = ("any", "project", "professional")
CRITERIA_ORIGINS = ("jd", "recruiter")
REQUIREMENT_KINDS = (
    "education",
    "certification",
    "experience",
    "location",
    "work_authorization",
    "language",
    "relocation",
    "custom",
)
ON_FAIL = ("not_eligible", "review", "flag")
IF_ABSENT = ("review", "fail")
SENIORITY_LEVELS = (
    "intern",
    "junior",
    "mid",
    "senior",
    "lead",
    "principal",
    "manager",
    "executive",
)
EDUCATION_LEVELS = ("diploma", "bachelor", "master", "doctorate")
_NO_ITEMS = text("'{}'::text[]")
EMBEDDING_DIMENSIONS = 1536
# A stored vector names the model that made it, and its length (ADR-0134).
EMBEDDING_NAMED = (
    "(embedding IS NULL) = (embedding_model IS NULL) "
    "AND (embedding IS NULL) = (embedding_dimensions IS NULL) "
    "AND (embedding IS NULL OR "
    "(embedding_model <> '' AND embedding_dimensions = vector_dims(embedding)))"
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Job(IdMixin, TenantMixin, TimestampMixin, Base):
    """A job (PRD §11). Its number is shown as JOB-0042. Every change writes a `job_versions`
    snapshot. It belongs to a team and a recruiter, which the resource scope filters on."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "number"),
        ForeignKeyConstraint(
            ["organization_id", "department_id"],
            ["departments.organization_id", "departments.id"],
        ),
        ForeignKeyConstraint(["organization_id", "team_id"], ["teams.organization_id", "teams.id"]),
        ForeignKeyConstraint(
            ["organization_id", "recruiter_id"], ["users.organization_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "hiring_manager_id"], ["users.organization_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "interview_template_id"],
            ["interview_templates.organization_id", "interview_templates.id"],
        ),
        CheckConstraint(EMBEDDING_NAMED, name="embedding_model"),
        CheckConstraint(_in("status", JOB_STATUSES), name="status"),
        CheckConstraint(
            f"work_model IS NULL OR {_in('work_model', WORK_MODELS)}", name="work_model"
        ),
        CheckConstraint(_in("employment_type", EMPLOYMENT_TYPES), name="employment_type"),
        CheckConstraint(
            "experience_min IS NULL OR experience_max IS NULL OR experience_min <= experience_max",
            name="experience_range",
        ),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="salary_range",
        ),
        CheckConstraint(
            f"seniority IS NULL OR {_in('seniority', SENIORITY_LEVELS)}", name="seniority"
        ),
    )

    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    department_id: Mapped[UUID | None]
    team_id: Mapped[UUID | None]
    location: Mapped[str | None] = mapped_column(Text)
    work_model: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str] = mapped_column(Text, server_default="full_time")
    experience_min: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    experience_max: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    description: Mapped[str] = mapped_column(Text, server_default="")
    responsibilities: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    qualifications: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    domain: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(Text)
    recruiter_id: Mapped[UUID | None]
    hiring_manager_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer)
    jd_document_id: Mapped[UUID | None]
    # PRD §11's "Interview Template": what new interviews for this job use by default (SP-07a).
    interview_template_id: Mapped[UUID | None]
    created_by: Mapped[UUID | None]
    # The role as the description names it (C8-35): other titles it goes by, its level and field.
    alternative_titles: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=_NO_ITEMS)
    seniority: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)


class JobSkill(Base):
    """A skill a job asks for: required, preferred or optional (PRD §17), linked to the taxonomy
    when the skill is known there. Since C8-35 (ADR-0093) a matching criterion too: technical or
    soft, weighted within its category, a gate when `mandatory`, needing at least `min_evidence`,
    with the alternatives a recruiter accepts and the description's own words."""

    __tablename__ = "job_skills"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        CheckConstraint(_in("importance", SKILL_IMPORTANCE), name="importance"),
        CheckConstraint(_in("kind", SKILL_KINDS), name="kind"),
        CheckConstraint("weight BETWEEN 1 AND 5", name="weight"),
        CheckConstraint(_in("min_evidence", MIN_EVIDENCE), name="min_evidence"),
        CheckConstraint(_in("origin", CRITERIA_ORIGINS), name="origin"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    skill_id: Mapped[UUID | None] = mapped_column(ForeignKey("skills.id"))
    importance: Mapped[str] = mapped_column(Text)
    min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    kind: Mapped[str] = mapped_column(Text, server_default="technical")
    weight: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    mandatory: Mapped[bool] = mapped_column(Boolean, server_default=false())
    min_evidence: Mapped[str] = mapped_column(Text, server_default="any")
    alternatives: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=_NO_ITEMS)
    quote: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text, server_default="recruiter")


class JobRequirement(Base):
    """A requirement of a job beyond its skills (C8-35, ADR-0093): education, a certification,
    experience, location, work authorisation, a language, relocation or anything else, with its
    `rule` (typed per kind), whether it's a gate (`mandatory`), what happens when a resume fails
    it (`on_fail`) and when a resume says nothing about it (`if_absent`)."""

    __tablename__ = "job_requirements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        CheckConstraint(_in("kind", REQUIREMENT_KINDS), name="kind"),
        CheckConstraint(_in("on_fail", ON_FAIL), name="on_fail"),
        CheckConstraint(_in("if_absent", IF_ABSENT), name="if_absent"),
        CheckConstraint(_in("origin", CRITERIA_ORIGINS), name="origin"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)
    rule: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    mandatory: Mapped[bool] = mapped_column(Boolean, server_default=false())
    on_fail: Mapped[str] = mapped_column(Text, server_default="not_eligible")
    if_absent: Mapped[str] = mapped_column(Text, server_default="review")
    quote: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text, server_default="recruiter")


class JobVersion(Base):
    """A snapshot of a job after a change: the job's fields and skills, and why it changed."""

    __tablename__ = "job_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
