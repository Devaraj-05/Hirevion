"""What AI and interviews cost (C9, audit Q159 and Q161; ADR-0138), and each backup and tested
restore (Q156; ADR-0139)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Double,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin


class AiBudgetNotice(Base):
    """A share of this month's AI budget was reached, and the administrators were told. The budget
    is part of the key: a raised one warns anew."""

    __tablename__ = "ai_budget_notices"
    __table_args__ = (CheckConstraint("percent BETWEEN 1 AND 100", name="percent"),)

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    month: Mapped[date] = mapped_column(primary_key=True)
    percent: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    budget_usd: Mapped[Decimal] = mapped_column(Numeric, primary_key=True)
    spent_usd: Mapped[Decimal] = mapped_column(Numeric)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class InterviewCost(TenantMixin, Base):
    """What one interview cost in US dollars, part by part (`ai/costs.py`). `stored_bytes` is what
    its files took, by class of recording: the files go when their retention ends, the cost of
    having kept them doesn't."""

    __tablename__ = "interview_costs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
    )

    interview_id: Mapped[UUID] = mapped_column(primary_key=True)
    computed_at: Mapped[datetime]
    price_version: Mapped[str] = mapped_column(Text)
    usd: Mapped[Decimal] = mapped_column(Numeric)
    estimated_usd: Mapped[Decimal] = mapped_column(Numeric)
    """The part of `usd` that rests on an estimated price."""
    unpriced_calls: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    stored_bytes: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class BackupRun(IdMixin, Base):
    """A backup, or a restore of the newest one that was checked. No organisation's data: the
    backup process writes it as the database's owner, and the app reads `operations_health()`."""

    __tablename__ = "backup_runs"
    __table_args__ = (
        CheckConstraint("kind IN ('backup', 'restore_test')", name="kind"),
        CheckConstraint("status IN ('ok', 'failed')", name="status"),
        Index("ix_backup_runs_kind_started_at", "kind", "started_at"),
    )

    kind: Mapped[str] = mapped_column(Text)
    backup: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime]
    seconds: Mapped[float] = mapped_column(Double)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
