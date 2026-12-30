"""Text and WhatsApp messages to candidates (Q113; ADR-0153)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

_CHANNEL = "channel IN ('sms', 'whatsapp')"


def _belongs(column: str, other: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", column],
        [f"{other}.organization_id", f"{other}.id"],
        ondelete="CASCADE",
    )


class TextSettings(Base):
    """An organisation's providers, senders and approved templates; nothing is sent without it."""

    __tablename__ = "text_settings"
    __table_args__ = (
        CheckConstraint("sms_provider IN ('twilio', 'msg91')", name="sms_provider"),
        CheckConstraint("whatsapp_provider IN ('twilio', 'meta')", name="whatsapp_provider"),
        CheckConstraint("per_day >= 0", name="per_day"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    sms_provider: Mapped[str | None] = mapped_column(Text)
    whatsapp_provider: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    templates: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    """The providers' keys (`integrations.crypto`)."""
    per_day: Mapped[int] = mapped_column(Integer, server_default=sql_text("500"))
    updated_by: Mapped[UUID | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TextConsent(IdMixin, TenantMixin, Base):
    """What a candidate agreed to for one channel: the number they proved to be theirs, the words
    they saw, and when; and when they stopped it. `pending_*` waits for the code."""

    __tablename__ = "text_consents"
    __table_args__ = (
        CheckConstraint(_CHANNEL, name="channel"),
        CheckConstraint(
            "agreed_at IS NULL OR (number IS NOT NULL AND wording <> '')", name="agreed"
        ),
        CheckConstraint("stopped_by IN ('portal', 'reply', 'provider')", name="stopped_by"),
        _belongs("candidate_id", "candidates"),
        UniqueConstraint("candidate_id", "channel"),
        Index("ix_text_consents_number", "organization_id", "number"),
    )

    candidate_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(Text)
    number: Mapped[str | None] = mapped_column(Text)
    agreed_at: Mapped[datetime | None]
    wording: Mapped[str | None] = mapped_column(Text)
    locale: Mapped[str | None] = mapped_column(Text)
    stopped_at: Mapped[datetime | None]
    stopped_by: Mapped[str | None] = mapped_column(Text)
    pending_number: Mapped[str | None] = mapped_column(Text)
    pending_wording: Mapped[str | None] = mapped_column(Text)
    code_hash: Mapped[str | None] = mapped_column(Text)
    code_expires_at: Mapped[datetime | None]
    code_attempts: Mapped[int] = mapped_column(SmallInteger, server_default=sql_text("0"))
    last_heard_at: Mapped[datetime | None]
    """When they last wrote to us: WhatsApp allows free words for 24 hours after it."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    @property
    def active(self) -> bool:
        return self.agreed_at is not None and self.stopped_at is None


class TextMessage(IdMixin, TenantMixin, Base):
    """One text to one candidate and what became of it. Waiting ones are the queue."""

    __tablename__ = "text_messages"
    __table_args__ = (
        CheckConstraint(_CHANNEL, name="channel"),
        CheckConstraint(
            "status IN ('waiting', 'sending', 'sent', 'delivered', 'read', 'failed', 'skipped')",
            name="status",
        ),
        _belongs("candidate_id", "candidates"),
        _belongs("application_id", "applications"),
        _belongs("interview_id", "interviews"),
        Index(
            "ix_text_messages_due",
            "due_at",
            postgresql_where=sql_text("status IN ('waiting', 'sending')"),
        ),
        Index(
            "uq_text_messages_provider_id",
            "organization_id",
            "provider",
            "provider_id",
            unique=True,
            postgresql_where=sql_text("provider_id IS NOT NULL"),
        ),
        Index("ix_text_messages_organization_id_created", "organization_id", "created_at"),
        Index("ix_text_messages_candidate_id", "candidate_id"),
        Index("ix_text_messages_application_id", "application_id"),
        Index("ix_text_messages_interview_id", "interview_id"),
    )

    candidate_id: Mapped[UUID]
    application_id: Mapped[UUID | None]
    interview_id: Mapped[UUID | None]
    purpose: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(Text)
    number: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    """As it is read; a code in it is hidden."""
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql_text("'{}'::jsonb"))
    sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    """The code, until it is sent."""
    status: Mapped[str] = mapped_column(Text, server_default="waiting")
    reason: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    provider_id: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default=sql_text("0"))
    segments: Mapped[int] = mapped_column(SmallInteger, server_default=sql_text("1"))
    cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    currency: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(server_default=func.now())
    useless_after: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    settled_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
