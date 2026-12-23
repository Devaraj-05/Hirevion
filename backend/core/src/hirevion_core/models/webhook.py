"""Outgoing webhooks (Q164; ADR-0127)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin


class WebhookEndpoint(IdMixin, TenantMixin, Base):
    """An address one of the organisation's own systems listens on."""

    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name"),
        CheckConstraint("length(url) BETWEEN 1 AND 2000", name="url"),
        CheckConstraint("cardinality(events) >= 1", name="events"),
        CheckConstraint("stopped_because IN ('gone', 'failing')", name="stopped_because"),
        UniqueConstraint("organization_id", "id"),
    )

    name: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    events: Mapped[list[str]] = mapped_column(ARRAY(Text))
    sealed_secrets: Mapped[bytes | None] = mapped_column(LargeBinary)
    """The signing secret and, for a while after a change, the one before it."""
    previous_secret_until: Mapped[datetime | None]
    enabled: Mapped[bool] = mapped_column(server_default=sql_text("true"))
    failing_since: Mapped[datetime | None]
    """The first attempt that failed since the last one that worked."""
    last_success_at: Mapped[datetime | None]
    stopped_at: Mapped[datetime | None]
    """When we turned it off ourselves, and why; empty when a person did."""
    stopped_because: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WebhookDelivery(IdMixin, TenantMixin, Base):
    """One event for one address. Sending an old one again makes a new row with its `event_id`."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('waiting', 'delivered', 'failed')", name="status"),
        CheckConstraint("attempts >= 0", name="attempts"),
        ForeignKeyConstraint(
            ["organization_id", "endpoint_id"],
            ["webhook_endpoints.organization_id", "webhook_endpoints.id"],
            ondelete="CASCADE",
        ),
        Index("ix_webhook_deliveries_endpoint", "endpoint_id", "created_at", "id"),
        Index(
            "ix_webhook_deliveries_due",
            "endpoint_id",
            "next_attempt_at",
            postgresql_where=sql_text("status = 'waiting'"),
        ),
    )

    endpoint_id: Mapped[UUID]
    event_id: Mapped[UUID]
    event: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'waiting'"))
    attempts: Mapped[int] = mapped_column(server_default=sql_text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_attempt_at: Mapped[datetime | None]
    response_status: Mapped[int | None]
    problem: Mapped[str | None] = mapped_column(Text)
    took_ms: Mapped[int | None]
    sent_again_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
