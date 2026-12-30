from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin
from hirevion_core.models.job import EMBEDDING_DIMENSIONS, EMBEDDING_NAMED

# PRD §18's screening stages; SP-04b sets `parsed`, SP-05 the rest. SP-07a adds `interview`
# (invited, in progress) and `interviewed` (the interview is complete).
APPLICATION_STAGES = (
    "uploaded",
    "parsed",
    "screened",
    "ranked",
    "review",
    "shortlisted",
    "rejected",
    "on_hold",
    "interview",
    "interviewed",
)
# "ats": imported by an integration (D6-2, ADR-0064).
# "past_candidates": found among the past candidates for another job (ADR-0144).
# "careers": sent by the candidate with the form on the careers page (ADR-0151).
APPLICATION_SOURCES = ("upload", "ats", "past_candidates", "careers")
# The application's eligibility bucket in its job's ranking (C8-39, ADR-0097).
BUCKETS = ("eligible", "review", "not_eligible")
# PRD §72's nine hiring statuses, in the order the pipeline shows them. The screening `stage`
# says how far the resume got; this says where the hiring stands (SP-17, ADR-0023).
HIRING_STATUSES = (
    "under_review",
    "shortlisted",
    "interview_invited",
    "interview_started",
    "interview_completed",
    "additional_review",
    "selected",
    "rejected",
    "on_hold",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Candidate(IdMixin, TenantMixin, TimestampMixin, Base):
    """A person, once per organisation however many resumes arrive (PRD §19). `profile` is the
    latest verified parse, with evidence; Aadhaar and PAN never reach it unmasked."""

    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "resume_document_id"],
            ["documents.organization_id", "documents.id"],
            use_alter=True,
        ),
        Index(
            "uq_candidates_organization_id_email",
            "organization_id",
            "email",
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
        Index("ix_candidates_organization_id_phone", "organization_id", "phone"),
        CheckConstraint(EMBEDDING_NAMED, name="embedding_model"),
        Index("ix_candidates_organization_id_updated_at", "organization_id", "updated_at", "id"),
        Index(
            "ix_candidates_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    phone: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(Text)
    headline: Mapped[str | None] = mapped_column(Text)
    profile: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    flags: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer)
    resume_document_id: Mapped[UUID | None]
    created_by: Mapped[UUID | None]


class CandidateSkill(Base):
    """A skill from a candidate's resume, linked to the taxonomy when it's known there."""

    __tablename__ = "candidate_skills"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        Index("ix_candidate_skills_name", "organization_id", text("lower(name)")),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    candidate_id: Mapped[UUID] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    skill_id: Mapped[UUID | None] = mapped_column(ForeignKey("skills.id"))
    years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))


class CandidateSearch(IdMixin, TenantMixin, Base):
    """The words a candidate is found by (ADR-0125): one row for what is known about them, and one
    for each of their resumes. Made anew by `refresh_candidate_search`, never written by hand."""

    __tablename__ = "candidate_search"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            ondelete="CASCADE",
        ),
        Index("ix_candidate_search_words", "words", postgresql_using="gin"),
        Index("ix_candidate_search_candidate_id", "candidate_id"),
        Index("ix_candidate_search_document_id", "document_id"),
    )

    candidate_id: Mapped[UUID]
    document_id: Mapped[UUID | None]
    who: Mapped[str] = mapped_column(TSVECTOR)
    """Name, email and phone alone: someone found by these comes first."""
    words: Mapped[str] = mapped_column(TSVECTOR)


class Application(IdMixin, TenantMixin, TimestampMixin, Base):
    """A candidate for a job, from the resume uploaded to it; screening (SP-05) moves its stage."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "job_id", "candidate_id"),
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id"], ["documents.organization_id", "documents.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "recruiter_id"], ["users.organization_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "hiring_manager_id"], ["users.organization_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "screening_result_id"],
            ["screening_results.organization_id", "screening_results.id"],
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["organization_id", "round_id"], ["job_rounds.organization_id", "job_rounds.id"]
        ),
        Index("ix_applications_job_id_rank", "job_id", "rank"),
        Index(
            "ix_applications_round_id", "round_id", postgresql_where=text("round_id IS NOT NULL")
        ),
        CheckConstraint(_in("stage", APPLICATION_STAGES), name="stage"),
        CheckConstraint(_in("source", APPLICATION_SOURCES), name="source"),
        CheckConstraint(_in("hiring_status", HIRING_STATUSES), name="hiring_status"),
        CheckConstraint(f"bucket IS NULL OR {_in('bucket', BUCKETS)}", name="bucket"),
    )

    candidate_id: Mapped[UUID] = mapped_column(index=True)
    job_id: Mapped[UUID]
    document_id: Mapped[UUID | None]
    stage: Mapped[str] = mapped_column(Text, server_default="uploaded")
    hiring_status: Mapped[str] = mapped_column(Text, server_default="under_review")
    # Which of the job's rounds they are in; null until someone places them (ADR-0124).
    round_id: Mapped[UUID | None]
    source: Mapped[str] = mapped_column(Text, server_default="upload")
    # Who looks after this candidate for this job; the job's recruiter and manager when unset.
    recruiter_id: Mapped[UUID | None]
    hiring_manager_id: Mapped[UUID | None]
    screening_result_id: Mapped[UUID | None]
    # Place in the job's ranking (1 is best); null until screened.
    rank: Mapped[int | None] = mapped_column(Integer)
    # Eligible, review or not eligible, from its eligibility with any verifications; null
    # for a result made before C8-37. Kept by the ranking (C8-39).
    bucket: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
