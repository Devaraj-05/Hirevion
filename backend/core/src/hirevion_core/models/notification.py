"""Notifications (Q115; ADR-0152)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin


def _belongs(column: str, other: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", column],
        [f"{other}.organization_id", f"{other}.id"],
        ondelete="CASCADE",
    )


class Notification(IdMixin, TenantMixin, Base):
    """One thing one person should know: ids, and what they mean is looked up when it is read.
    What repeats while it is unread is counted here instead of making a new one."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("count >= 1", name="count"),
        _belongs("user_id", "users"),
        _belongs("job_id", "jobs"),
        _belongs("interview_id", "interviews"),
        _belongs("candidate_id", "candidates"),
        Index(
            "uq_notifications_unread",
            "user_id",
            "kind",
            "group_key",
            unique=True,
            postgresql_where=sql_text("read_at IS NULL"),
        ),
        Index("ix_notifications_user_id", "user_id", "last_at", "id"),
        Index(
            "ix_notifications_due",
            "email_due_at",
            postgresql_where=sql_text("email_due_at IS NOT NULL"),
        ),
        Index("ix_notifications_job_id", "job_id"),
        Index("ix_notifications_interview_id", "interview_id"),
        Index("ix_notifications_candidate_id", "candidate_id"),
    )

    user_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(Text)
    group_key: Mapped[str] = mapped_column(Text)
    """What counts as the same thing again: a job, an interview, an address."""
    count: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))
    job_id: Mapped[UUID | None]
    interview_id: Mapped[UUID | None]
    """The latest one, when it stands for several."""
    candidate_id: Mapped[UUID | None]
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    """The rest of what it says, never anything personal."""
    in_app: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    """False: they want it by email only."""
    first_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_at: Mapped[datetime] = mapped_column(server_default=func.now())
    read_at: Mapped[datetime | None]
    email_due_at: Mapped[datetime | None]
    """When it goes out by email; none when it doesn't, or has."""
    emailed_at: Mapped[datetime | None]


class NotificationSettings(TenantMixin, Base):
    """What someone changed about how they are told. Without a row, the defaults."""

    __tablename__ = "notification_settings"
    __table_args__ = (
        CheckConstraint("(quiet_from IS NULL) = (quiet_until IS NULL)", name="quiet"),
        CheckConstraint(
            "quiet_from BETWEEN 0 AND 1439 AND quiet_until BETWEEN 0 AND 1439 "
            "AND daily_at BETWEEN 0 AND 1439",
            name="minutes",
        ),
        _belongs("user_id", "users"),
    )

    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    choices: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    """`{kind: {"in_app": bool, "email": "off" | "now" | "daily"}}`, for the kinds changed."""
    timezone: Mapped[str | None] = mapped_column(Text)
    """None: the organisation's."""
    quiet_from: Mapped[int | None] = mapped_column(SmallInteger)
    quiet_until: Mapped[int | None] = mapped_column(SmallInteger)
    """Minutes after midnight, in their time zone. Both none: no quiet hours."""
    daily_at: Mapped[int] = mapped_column(SmallInteger, server_default=sql_text("540"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class CandidateUpdateMark(TenantMixin, Base):
    """Until when a candidate has seen what they were told, in the portal."""

    __tablename__ = "candidate_update_marks"
    __table_args__ = (_belongs("account_id", "candidate_accounts"),)

    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
