"""A job's own rounds, and the candidates' moves between them (ADR-0124).

A round says where a candidate stands in the job's process. It isn't a second hiring status: the
nine statuses (ADR-0023) still say what was decided, and a round never decides anything."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

ROUND_KINDS = ("ai_interview", "live_interview", "assessment", "hr", "other")


class JobRound(IdMixin, TenantMixin, TimestampMixin, Base):
    """One round of a job. It is renamed, moved and archived, never deleted: the history of who
    was in it keeps its name."""

    __tablename__ = "job_rounds"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "owner_id"], ["users.organization_id", "users.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "interview_template_id"],
            ["interview_templates.organization_id", "interview_templates.id"],
        ),
        CheckConstraint(f"kind IN ({', '.join(repr(kind) for kind in ROUND_KINDS)})", name="kind"),
        CheckConstraint("length(btrim(name)) > 0", name="name"),
        CheckConstraint("interview_template_id IS NULL OR kind = 'ai_interview'", name="template"),
        Index(
            "uq_job_rounds_name",
            "job_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index("ix_job_rounds_job_id", "job_id", "position"),
    )

    job_id: Mapped[UUID]
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[UUID | None]
    """Who looks after the round; the job's recruiter when unset."""
    instructions: Mapped[str] = mapped_column(Text, server_default="")
    """What the people who hold the round should know. Candidates never see it."""
    interview_template_id: Mapped[UUID | None]
    """An AI interview round's own set-up; the job's template when unset."""
    archived_at: Mapped[datetime | None]


class RoundMove(IdMixin, TenantMixin, Base):
    """A person moved a candidate from one round to another, and said why."""

    __tablename__ = "round_moves"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "from_round_id"], ["job_rounds.organization_id", "job_rounds.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "to_round_id"], ["job_rounds.organization_id", "job_rounds.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "actor_id"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason"),
        CheckConstraint("from_round_id IS DISTINCT FROM to_round_id", name="moved"),
        Index("ix_round_moves_application_id", "application_id", "created_at"),
    )

    application_id: Mapped[UUID]
    from_round_id: Mapped[UUID | None]
    to_round_id: Mapped[UUID | None]
    actor_id: Mapped[UUID]
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
