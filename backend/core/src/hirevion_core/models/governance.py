"""Governance records (D5-1 SP-22): legal holds that keep a candidate's or an interview's data
from retention and erasure until a person releases them (PRD §84, §83; ADR-0056)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

HOLD_SUBJECTS = ("candidate", "interview")


class LegalHold(IdMixin, TenantMixin, Base):
    __tablename__ = "legal_holds"
    __table_args__ = (
        CheckConstraint(
            f"subject_type IN ({', '.join(repr(s) for s in HOLD_SUBJECTS)})",
            name="subject_type",
        ),
        CheckConstraint("length(reason) BETWEEN 1 AND 1000", name="reason"),
        Index("ix_legal_holds_subject", "organization_id", "subject_type", "subject_id"),
        Index(
            "ux_legal_holds_active",
            "organization_id",
            "subject_type",
            "subject_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
    )

    subject_type: Mapped[str] = mapped_column(Text)
    subject_id: Mapped[UUID]
    reason: Mapped[str] = mapped_column(Text)
    placed_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    released_by: Mapped[UUID | None]
    released_at: Mapped[datetime | None]
    release_reason: Mapped[str | None] = mapped_column(Text)
