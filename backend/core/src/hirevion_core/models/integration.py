"""ATS integrations (D6-2 SP-20; ADR-0064)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

LINK_KINDS = ("job", "candidate", "application")
RUN_STATUSES = ("running", "succeeded", "failed")


class Integration(IdMixin, TenantMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (CheckConstraint("length(name) BETWEEN 1 AND 80", name="name"),)

    provider: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    sealed_secrets: Mapped[bytes | None] = mapped_column(LargeBinary)
    enabled: Mapped[bool] = mapped_column(server_default=sql_text("true"))
    last_sync_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class IntegrationLink(IdMixin, TenantMixin, Base):
    """An external record's local counterpart: what makes a sync idempotent."""

    __tablename__ = "integration_links"
    __table_args__ = (
        CheckConstraint("kind IN ('job', 'candidate', 'application')", name="kind"),
        CheckConstraint("length(external_id) BETWEEN 1 AND 200", name="external_id"),
        Index(
            "ux_integration_links_external", "integration_id", "kind", "external_id", unique=True
        ),
        Index("ix_integration_links_local", "integration_id", "kind", "local_id"),
    )

    integration_id: Mapped[UUID] = mapped_column(ForeignKey("integrations.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str] = mapped_column(Text)
    local_id: Mapped[UUID]
    pushed_evaluation_id: Mapped[UUID | None]
    synced_at: Mapped[datetime] = mapped_column(server_default=func.now())


class IntegrationRun(IdMixin, TenantMixin, Base):
    __tablename__ = "integration_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status"),
        Index("ix_integration_runs_integration", "integration_id", "started_at"),
    )

    integration_id: Mapped[UUID] = mapped_column(ForeignKey("integrations.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[UUID | None]
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
