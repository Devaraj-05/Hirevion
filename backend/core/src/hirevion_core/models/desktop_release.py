from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

DESKTOP_CHANNELS = ("stable", "beta")
DESKTOP_ARCHES = ("x64", "arm64")
RELEASE_STATUSES = ("draft", "published", "withdrawn")
APP_CHECK_OUTCOMES = ("verified", "outdated", "unknown_build", "altered", "unanswered")


class DesktopRelease(IdMixin, TimestampMixin, Base):
    """A build of the desktop app (master plan §6.18 Super Admin "Desktop releases"): platform
    data, the same for every organisation, so it has no `organization_id`."""

    __tablename__ = "desktop_releases"
    __table_args__ = (
        UniqueConstraint("channel", "arch", "version"),
        CheckConstraint("channel IN ('stable', 'beta')", name="channel"),
        CheckConstraint("arch IN ('x64', 'arm64')", name="arch"),
        CheckConstraint("status IN ('draft', 'published', 'withdrawn')", name="status"),
        CheckConstraint("rollout_percent BETWEEN 0 AND 100", name="rollout_percent"),
        CheckConstraint("executable_sha256 ~ '^[0-9a-f]{64}$'", name="executable_sha256"),
    )

    version: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(Text, server_default="stable")
    arch: Mapped[str] = mapped_column(Text, server_default="x64")
    notes: Mapped[str] = mapped_column(Text, server_default="")
    url: Mapped[str] = mapped_column(Text)
    signature: Mapped[str] = mapped_column(Text)
    executable_sha256: Mapped[str | None] = mapped_column(Text)
    """The installed program file's own fingerprint, after signing: what a running app must have
    (ADR-0115). Without it the server can't tell this release from a changed copy."""
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    rollout_percent: Mapped[int] = mapped_column(Integer, server_default=text("100"))
    published_at: Mapped[datetime | None]
    created_by: Mapped[UUID | None]


class DesktopChannel(Base):
    """A release channel and the oldest app version it still lets sign in (PRD §28)."""

    __tablename__ = "desktop_channels"
    __table_args__ = (CheckConstraint("channel IN ('stable', 'beta')", name="channel"),)

    channel: Mapped[str] = mapped_column(Text, primary_key=True)
    minimum_version: Mapped[str] = mapped_column(Text, server_default="0.0.0")
    download_url: Mapped[str] = mapped_column(Text, server_default="")
    updated_by: Mapped[UUID | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AppCheck(IdMixin, TenantMixin, Base):
    """One answer of the interview app to the server's question what it is (ADR-0115), or that it
    didn't answer. Never changed."""

    __tablename__ = "app_checks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "outcome IN ('verified', 'outdated', 'unknown_build', 'altered', 'unanswered')",
            name="outcome",
        ),
        Index("ix_app_checks_interview_id", "interview_id", "checked_at"),
    )

    interview_id: Mapped[UUID]
    checked_at: Mapped[datetime]
    outcome: Mapped[str] = mapped_column(Text)
    reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    during_interview: Mapped[bool] = mapped_column(Boolean, server_default=false())
    app_version: Mapped[str | None] = mapped_column(Text)
    channel: Mapped[str | None] = mapped_column(Text)
    arch: Mapped[str | None] = mapped_column(Text)
    executable_sha256: Mapped[str | None] = mapped_column(Text)
    signature: Mapped[str | None] = mapped_column(Text)
    clock_offset_seconds: Mapped[int | None] = mapped_column(Integer)
    """The PC's clock less the server's."""
    release_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("desktop_releases.id", ondelete="SET NULL")
    )
    device_jkt: Mapped[str | None] = mapped_column(Text)
