from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin


class ScreeningConfig(IdMixin, TenantMixin, TimestampMixin, Base):
    """How a job's candidates are weighed (PRD §17; scheme 2 since C8-39, ADR-0097): the
    organisation's default (`job_id` null) or a job's own. Only what differs from the defaults
    need be stored. Each save increments `version`; results record the version they used."""

    __tablename__ = "screening_configs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        Index(
            "uq_screening_configs_organization_default",
            "organization_id",
            unique=True,
            postgresql_where=text("job_id IS NULL"),
        ),
        Index(
            "uq_screening_configs_organization_id_job_id",
            "organization_id",
            "job_id",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
        ),
    )

    job_id: Mapped[UUID | None]
    weights: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    credits: Mapped[dict[str, float]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    thresholds: Mapped[dict[str, float]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    policies: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    blind: Mapped[bool] = mapped_column(Boolean, server_default=true())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    updated_by: Mapped[UUID | None]


class ScreeningResult(IdMixin, TenantMixin, Base):
    """One application's screening (PRD §16): the match score, each factor with its evidence,
    and what's missing. Results are immutable; screening again with the same inputs reuses one
    (`cache_key`). One figure is worked out again when the embedding model changes: the
    similarity, which is no part of the score (ADR-0134)."""

    __tablename__ = "screening_results"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "cache_key"),
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        CheckConstraint(
            "match_category IS NULL OR match_category IN "
            "('strong', 'good', 'partial', 'limited', 'review')",
            name="match_category",
        ),
        CheckConstraint(
            "(semantic_similarity IS NULL) = (similarity_model IS NULL)", name="similarity_model"
        ),
    )

    application_id: Mapped[UUID] = mapped_column(index=True)
    job_id: Mapped[UUID]
    candidate_id: Mapped[UUID]
    cache_key: Mapped[str] = mapped_column(Text)
    job_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    config_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    prompt_version: Mapped[str] = mapped_column(Text, server_default="")
    model: Mapped[str] = mapped_column(Text, server_default="")
    # Whether the AI read a blind resume (no name or personal details); null for results made
    # before this was recorded.
    blind: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[int] = mapped_column(Integer)
    factors: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    skill_match: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    experience: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    strengths: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    concerns: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    missing: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    knockouts: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    semantic_similarity: Mapped[float | None] = mapped_column(Float)
    # The one model both of its vectors came from (ADR-0134).
    similarity_model: Mapped[str | None] = mapped_column(Text)
    # Each requirement and gate skill as the resume showed it, and the overall (C8-37, ADR-0095);
    # null for results made before. A recruiter's verifications are kept apart and laid over it.
    eligibility: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Scoring v2 (C8-39, ADR-0097); 1 for results made before, whose v2 columns are null.
    scoring_version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    criteria: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """The matching record (C8-38): each skill and judged criterion with its evidence."""
    categories: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """Per category: score (0 to 1), weight, contribution (points), applicable."""
    match_category: Mapped[str | None] = mapped_column(Text)
    relevant_months: Mapped[int | None] = mapped_column(Integer)
    total_months: Mapped[int | None] = mapped_column(Integer)
    evidence_coverage: Mapped[float | None] = mapped_column(Float)
    required_coverage: Mapped[float | None] = mapped_column(Float)
    must_have_score: Mapped[float | None] = mapped_column(Float)
    responsibilities_score: Mapped[float | None] = mapped_column(Float)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RequirementVerification(IdMixin, TenantMixin, TimestampMixin, Base):
    """A recruiter's word on one of an application's requirements or gate skills (C8-37,
    ADR-0095): met (`pass`) or not (`fail`), and why. `key` is the eligibility item's, so the
    verification holds across new results until what the requirement checks changes."""

    __tablename__ = "requirement_verifications"
    __table_args__ = (
        UniqueConstraint("organization_id", "application_id", "key"),
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("status IN ('pass', 'fail')", name="status"),
    )

    application_id: Mapped[UUID] = mapped_column(index=True)
    key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    verified_by: Mapped[UUID | None]


class ApplicationHistory(IdMixin, TenantMixin, Base):
    """Every change to an application's stage or assignment (PRD §18: overrides audited), with
    the score and rank it had at the time."""

    __tablename__ = "application_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            ondelete="CASCADE",
        ),
    )

    application_id: Mapped[UUID] = mapped_column(index=True)
    from_stage: Mapped[str | None] = mapped_column(Text)
    to_stage: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer)
    rank: Mapped[int | None] = mapped_column(Integer)
    override: Mapped[bool] = mapped_column(Boolean, server_default=false())
    actor_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
