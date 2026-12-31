"""A technical problem a candidate reported from the interview app, with the app's own log
(SP-23, ADR-0174).

Kept apart from everything the interview is judged by. It goes with its interview, and by itself
after a month."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

REPORT_CLIENTS = ("app", "browser")
LOG_CHARACTERS = 200_000
KEPT_DAYS = 30
"""How long a report is kept, whatever the organisation keeps its interviews for."""


class ProblemReport(IdMixin, TenantMixin, Base):
    __tablename__ = "problem_reports"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("interview_id", "number"),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "closed_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(
            f"client IN ({', '.join(repr(value) for value in REPORT_CLIENTS)})", name="client"
        ),
        CheckConstraint("number > 0", name="number"),
        CheckConstraint(f"length(log) <= {LOG_CHARACTERS}", name="log"),
        CheckConstraint("agreed_to <> ''", name="agreed_to"),
        CheckConstraint("num_nonnulls(closed_at, closed_by) IN (0, 2)", name="closed"),
    )

    interview_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    number: Mapped[int] = mapped_column(Integer)
    """The interview's first report, its second: the end of the reference people quote."""
    interview_status: Mapped[str] = mapped_column(Text)
    client: Mapped[str] = mapped_column(Text)
    app_version: Mapped[str] = mapped_column(Text)
    os: Mapped[str] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, server_default="")
    """What the candidate wrote about it."""
    log: Mapped[str] = mapped_column(Text, server_default="")
    """The app's log as the candidate saw it before agreeing, personal data removed."""
    shortened: Mapped[bool] = mapped_column(Boolean)
    """The beginning of the log was left out."""
    agreed_to: Mapped[str] = mapped_column(Text)
    """The version of the words they agreed to."""
    closed_at: Mapped[datetime | None]
    closed_by: Mapped[UUID | None]
