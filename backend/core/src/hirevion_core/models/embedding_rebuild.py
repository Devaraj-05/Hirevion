from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Integer, Numeric, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

REBUILD_STATUSES = ("running", "waiting", "done")


class EmbeddingRebuild(IdMixin, TenantMixin, TimestampMixin, Base):
    """An organisation's vectors being made again with another embedding model (ADR-0134): how
    many there were to make, how many are made, what it cost, and why it waits when it does."""

    __tablename__ = "embedding_rebuilds"
    __table_args__ = (
        UniqueConstraint("organization_id", "model", "dimensions"),
        CheckConstraint(
            f"status IN ({', '.join(repr(one) for one in REBUILD_STATUSES)})", name="status"
        ),
    )

    model: Mapped[str] = mapped_column(Text)
    dimensions: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default="running")
    reason: Mapped[str | None] = mapped_column(Text)
    """Why it waits: the budget is spent, or the AI doesn't answer."""
    total: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    done: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    failed: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    """What the AI refused, by id: these keep their old vector, which is compared with nothing."""
    input_tokens: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6), server_default=text("0"))
    estimated_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    leased_until: Mapped[datetime | None]
    """One worker at a time; a worker that dies gives it up when this passes."""
