"""Emails to candidates and what became of every email (ADR-0121)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

# What a message is about. The last three follow a person's decision of the same name.
PURPOSES = ("general", "shortlisted", "selected", "rejected")
# waiting: in the queue. sent: the mail server took it. delivered, bounced: what the provider or
# the receiving server said afterwards. failed: given up on. skipped: its address was blocked.
DELIVERY_STATUSES = ("waiting", "sent", "delivered", "bounced", "failed", "skipped")
# scheduled: waits for its time. queued: handed to the mail queue, whose delivery says the rest.
MESSAGE_STATUSES = ("scheduled", "queued", "skipped", "cancelled")
BLOCK_REASONS = ("bounced", "complaint", "unsubscribed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class MailDelivery(IdMixin, TenantMixin, Base):
    """One queued email and what became of it. Its id is the outbox event's. It holds no text:
    a message's is in `candidate_messages`, an invitation's in `invitations`."""

    __tablename__ = "mail_deliveries"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("status", DELIVERY_STATUSES), name="status"),
        Index("ix_mail_deliveries_candidate_id", "candidate_id", "created_at"),
        Index(
            "ix_mail_deliveries_provider_id",
            "provider_id",
            postgresql_where=text("provider_id IS NOT NULL"),
        ),
        Index(
            "ix_mail_deliveries_created_at",
            "created_at",
            postgresql_where=text("candidate_id IS NULL"),
        ),
    )

    candidate_id: Mapped[UUID | None]
    template: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(CITEXT)
    status: Mapped[str] = mapped_column(Text, server_default="waiting")
    permanent: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    """A bounce that will happen again: the address doesn't exist."""
    detail: Mapped[str | None] = mapped_column(Text)
    """What the mail server said, in its own words."""
    provider_id: Mapped[str | None] = mapped_column(Text)
    """The mail provider's own id for it, from its answer when it took the email."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]
    settled_at: Mapped[datetime | None]
    """When it was delivered, bounced, given up on or skipped."""


class MailBlock(IdMixin, TenantMixin, Base):
    """An address that gets no more email: it doesn't exist (`bounced`, which stops everything),
    or its owner said so (`complaint`, `unsubscribed`, which stop recruiters' messages only)."""

    __tablename__ = "mail_blocks"
    __table_args__ = (
        UniqueConstraint("organization_id", "address", "reason"),
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("reason", BLOCK_REASONS), name="reason"),
        Index("ix_mail_blocks_candidate_id", "candidate_id"),
    )

    address: Mapped[str] = mapped_column(CITEXT)
    reason: Mapped[str] = mapped_column(Text)
    candidate_id: Mapped[UUID | None]
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MessageTemplate(IdMixin, TenantMixin, TimestampMixin, Base):
    """The organisation's own text for a message; its earlier versions are kept."""

    __tablename__ = "message_templates"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "updated_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("purpose", PURPOSES), name="purpose"),
        Index(
            "uq_message_templates_name",
            "organization_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    purpose: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    updated_by: Mapped[UUID]
    archived_at: Mapped[datetime | None]


class MessageTemplateVersion(IdMixin, TenantMixin, Base):
    __tablename__ = "message_template_versions"
    __table_args__ = (
        UniqueConstraint("template_id", "version"),
        ForeignKeyConstraint(
            ["organization_id", "template_id"],
            ["message_templates.organization_id", "message_templates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "created_by"], ["users.organization_id", "users.id"]
        ),
    )

    template_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MessageBatch(IdMixin, TenantMixin, Base):
    """What a person sent to one candidate or many at once: the text with its fields unfilled."""

    __tablename__ = "message_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "template_id"],
            ["message_templates.organization_id", "message_templates.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "created_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("purpose", PURPOSES), name="purpose"),
        Index("ix_message_batches_job_id", "job_id", "created_at"),
    )

    job_id: Mapped[UUID | None]
    """The job of everyone in it; none when they applied for different jobs."""
    purpose: Mapped[str] = mapped_column(Text)
    template_id: Mapped[UUID | None]
    template_version: Mapped[int | None] = mapped_column(Integer)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    send_at: Mapped[datetime | None]
    """When it goes out; at once when unset."""
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CandidateMessage(IdMixin, TenantMixin, Base):
    """The email to one candidate: private, with the text exactly as they get it."""

    __tablename__ = "candidate_messages"
    __table_args__ = (
        UniqueConstraint("batch_id", "application_id"),
        ForeignKeyConstraint(
            ["organization_id", "batch_id"],
            ["message_batches.organization_id", "message_batches.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "delivery_id"],
            ["mail_deliveries.organization_id", "mail_deliveries.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "cancelled_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("status", MESSAGE_STATUSES), name="status"),
        CheckConstraint("(status = 'queued') = (delivery_id IS NOT NULL)", name="queued"),
        CheckConstraint("status <> 'scheduled' OR send_at IS NOT NULL", name="scheduled"),
        Index("ix_candidate_messages_application_id", "application_id", "created_at"),
        Index("ix_candidate_messages_candidate_id", "candidate_id"),
        Index("ix_candidate_messages_delivery_id", "delivery_id"),
        Index(
            "ix_candidate_messages_due",
            "send_at",
            postgresql_where=text("status = 'scheduled'"),
        ),
    )

    batch_id: Mapped[UUID]
    candidate_id: Mapped[UUID]
    application_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    """Why it was skipped or cancelled, as a code."""
    subject: Mapped[str] = mapped_column(Text, server_default="")
    body: Mapped[str] = mapped_column(Text, server_default="")
    send_at: Mapped[datetime | None]
    delivery_id: Mapped[UUID | None]
    cancelled_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=text("clock_timestamp()"))
