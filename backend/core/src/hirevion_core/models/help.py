"""A candidate's request for help from a person, and what was written about it (ADR-0116).

Kept apart from everything the interview is judged by: no report, score or proctoring view reads
these tables. They go with their interview."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

HELP_REASONS = ("sound", "camera", "computer", "interview", "other")
HELP_CLOSERS = ("candidate", "team")
HELP_SENDERS = ("candidate", "team")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class HelpRequest(IdMixin, TenantMixin, Base):
    __tablename__ = "help_requests"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["organization_id", "seen_by"], ["users.organization_id", "users.id"]),
        CheckConstraint(_in("reason", HELP_REASONS), name="reason"),
        CheckConstraint(f"closed_by IS NULL OR {_in('closed_by', HELP_CLOSERS)}", name="closed_by"),
        CheckConstraint("num_nonnulls(closed_at, closed_by) IN (0, 2)", name="closed"),
        CheckConstraint("num_nonnulls(seen_at, seen_by) IN (0, 2)", name="seen"),
        # One conversation at a time.
        Index(
            "uq_help_requests_open",
            "interview_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        Index("ix_help_requests_interview_id", "interview_id", "created_at"),
        # What every recruiter's page asks for every few seconds.
        Index(
            "ix_help_requests_waiting",
            "organization_id",
            "created_at",
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    interview_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    reason: Mapped[str] = mapped_column(Text)
    interview_status: Mapped[str] = mapped_column(Text)
    """The interview's status when they asked: before, during or after it."""
    paused: Mapped[bool] = mapped_column(Boolean)
    """Whether the interview waited for it."""
    seen_at: Mapped[datetime | None]
    seen_by: Mapped[UUID | None]
    answered_at: Mapped[datetime | None]
    """When a person first wrote back."""
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[str | None] = mapped_column(Text)


class HelpMessage(IdMixin, TenantMixin, Base):
    __tablename__ = "help_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "request_id"],
            ["help_requests.organization_id", "help_requests.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["organization_id", "user_id"], ["users.organization_id", "users.id"]),
        CheckConstraint(_in("sender", HELP_SENDERS), name="sender"),
        CheckConstraint("(sender = 'team') = (user_id IS NOT NULL)", name="user"),
        CheckConstraint("length(btrim(text)) > 0", name="text"),
        Index("ix_help_messages_request_id", "request_id", "created_at"),
    )

    request_id: Mapped[UUID]
    interview_id: Mapped[UUID]
    """Whose data it is: a person's export and erasure go by this (ADR-0056)."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sender: Mapped[str] = mapped_column(Text)
    user_id: Mapped[UUID | None]
    text: Mapped[str] = mapped_column(Text)
