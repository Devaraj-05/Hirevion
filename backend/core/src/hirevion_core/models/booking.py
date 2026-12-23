"""Times a recruiter offers and the candidates who took one (Q109; ADR-0122)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin


class BookingPage(IdMixin, TenantMixin, TimestampMixin, Base):
    """The times offered for one job: how long each is, how many people it takes and until when
    a candidate may choose, move or give one up."""

    __tablename__ = "booking_pages"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "created_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint("slot_minutes BETWEEN 15 AND 1440", name="slot_minutes"),
        CheckConstraint("per_time BETWEEN 1 AND 200", name="per_time"),
        CheckConstraint("notice_minutes BETWEEN 0 AND 20160", name="notice_minutes"),
        CheckConstraint("change_minutes BETWEEN 0 AND 20160", name="change_minutes"),
        Index("ix_booking_pages_job_id", "job_id", "created_at"),
    )

    job_id: Mapped[UUID]
    created_by: Mapped[UUID]
    timezone: Mapped[str] = mapped_column(Text)
    slot_minutes: Mapped[int] = mapped_column(Integer)
    per_time: Mapped[int] = mapped_column(Integer)
    """How many people may take the same time."""
    notice_minutes: Mapped[int] = mapped_column(Integer)
    """A time can be taken until this long before it starts."""
    change_minutes: Mapped[int] = mapped_column(Integer)
    """A taken time can be moved or given up until this long before it starts."""
    book_by: Mapped[datetime | None]
    """After it nobody can choose any more, whatever times are left."""
    closed_at: Mapped[datetime | None]


class BookingSlot(IdMixin, TenantMixin, Base):
    """One time on offer."""

    __tablename__ = "booking_slots"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("page_id", "starts_at"),
        ForeignKeyConstraint(
            ["organization_id", "page_id"],
            ["booking_pages.organization_id", "booking_pages.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("starts_at < ends_at", name="order"),
    )

    page_id: Mapped[UUID]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]


class Booking(Base):
    """The time a candidate took for their interview, and which of its places. Two people can't
    have the same place: the database refuses the second. What changed is in the interview's
    history; this is only how things stand."""

    __tablename__ = "bookings"
    __table_args__ = (
        UniqueConstraint("slot_id", "seat"),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        # No cascade: a time somebody has taken can't be removed under them.
        ForeignKeyConstraint(
            ["organization_id", "slot_id"], ["booking_slots.organization_id", "booking_slots.id"]
        ),
        CheckConstraint("seat >= 1", name="seat"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    interview_id: Mapped[UUID] = mapped_column(primary_key=True)
    slot_id: Mapped[UUID]
    seat: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
