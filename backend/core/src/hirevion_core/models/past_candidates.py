"""Past candidates for new jobs (audit Q102; ADR-0144), and whether an organisation asks its
candidates for protected details (Q95; ADR-0143). The details themselves have no model here: they
are in a schema of their own that nothing in this package can read."""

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

CONSENT_CHANNELS = ("portal", "careers")
CONTACT_ACTIONS = ("invited", "added")
CONTACT_STATUSES = ("waiting", "accepted", "declined", "added")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class FutureJobConsent(IdMixin, TenantMixin, Base):
    """A candidate agreed to be kept for future jobs (the purpose `future_jobs`): in which words,
    where, and until when. At most one stands at a time; one taken back stays as the record of
    it."""

    __tablename__ = "future_job_consents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "candidate_id"],
            ["candidates.organization_id", "candidates.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("channel", CONSENT_CHANNELS), name="channel"),
        Index(
            "uq_future_job_consents_standing",
            "organization_id",
            "candidate_id",
            unique=True,
            postgresql_where=text("withdrawn_at IS NULL"),
        ),
        Index("ix_future_job_consents_candidate_id", "candidate_id"),
    )

    candidate_id: Mapped[UUID]
    channel: Mapped[str] = mapped_column(Text)
    notice_version: Mapped[str] = mapped_column(Text)
    wording: Mapped[str] = mapped_column(Text)
    """The words they agreed to."""
    locale: Mapped[str] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    given_at: Mapped[datetime] = mapped_column(server_default=func.now())
    keep_until: Mapped[datetime]
    withdrawn_at: Mapped[datetime | None]


class PastCandidateContact(IdMixin, TenantMixin, Base):
    """A person a recruiter wrote to about a job after finding them among the past candidates:
    invited to apply (`waiting` until they answer) or added to the job. Once a job."""

    __tablename__ = "past_candidate_contacts"
    __table_args__ = (
        UniqueConstraint("organization_id", "job_id", "candidate_id"),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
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
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "created_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("action", CONTACT_ACTIONS), name="action"),
        CheckConstraint(_in("status", CONTACT_STATUSES), name="status"),
        Index("ix_past_candidate_contacts_candidate_id", "candidate_id"),
        Index("ix_past_candidate_contacts_application_id", "application_id"),
    )

    job_id: Mapped[UUID]
    candidate_id: Mapped[UUID]
    application_id: Mapped[UUID | None]
    delivery_id: Mapped[UUID | None]
    action: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    answered_at: Mapped[datetime | None]


class ProtectedDetailsSettings(TimestampMixin, Base):
    """Whether an organisation asks for protected details, which ones, and who confirmed that
    legal advice was taken. Off without that: the database refuses it."""

    __tablename__ = "protected_details_settings"
    __table_args__ = (
        CheckConstraint("least_group BETWEEN 5 AND 100", name="least_group"),
        CheckConstraint("keep_days BETWEEN 30 AND 3650", name="keep_days"),
        CheckConstraint("NOT enabled OR advice_confirmed_at IS NOT NULL", name="advice"),
    )

    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    country: Mapped[str] = mapped_column(Text, server_default="IN")
    questions: Mapped[list[str]] = mapped_column(ARRAY(Text))
    least_group: Mapped[int] = mapped_column(Integer, server_default=text("10"))
    """The fewest people a figure may be about."""
    keep_days: Mapped[int] = mapped_column(Integer, server_default=text("730"))
    advice_confirmed_by: Mapped[UUID | None]
    advice_confirmed_at: Mapped[datetime | None]
    advice_note: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[UUID | None]
