"""An organisation's careers page, and what people send with its form (Q104; ADR-0151)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

CAREERS_STATUSES = ("waiting", "confirmed", "repeated")
_ITEMS = sql_text("'[]'::jsonb")
_NOTHING = sql_text("'{}'::jsonb")


class CareersPage(TimestampMixin, Base):
    """One per organisation: where the page is, whether anyone can open it, and what it says."""

    __tablename__ = "careers_pages"
    __table_args__ = (
        CheckConstraint("slug::text ~ '^[a-z0-9]([a-z0-9-]{1,58}[a-z0-9])$'", name="slug"),
        UniqueConstraint("slug"),
        ForeignKeyConstraint(
            ["organization_id", "updated_by"], ["users.organization_id", "users.id"]
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True, index=True
    )
    slug: Mapped[str] = mapped_column(CITEXT)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=false())
    intro: Mapped[str] = mapped_column(Text, server_default="")
    privacy_url: Mapped[str | None] = mapped_column(Text)
    """The organisation's own privacy notice, linked beside ours."""
    updated_by: Mapped[UUID | None]


class JobPosting(TimestampMixin, Base):
    """A job on the careers page. It is there while it is `published`, the job is open and
    `closes_on` hasn't passed; the page works that out each time it is read."""

    __tablename__ = "job_postings"
    __table_args__ = (
        CheckConstraint("NOT published OR published_at IS NOT NULL", name="published"),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["organization_id", "updated_by"], ["users.organization_id", "users.id"]
        ),
    )

    job_id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    published: Mapped[bool] = mapped_column(Boolean, server_default=false())
    published_at: Mapped[datetime | None]
    """When it was first shown."""
    closes_on: Mapped[date | None]
    """The last day to apply, in the organisation's time zone."""
    show_salary: Mapped[bool] = mapped_column(Boolean, server_default=false())
    questions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=_ITEMS)
    updated_by: Mapped[UUID | None]


class CareersApplication(IdMixin, TenantMixin, TimestampMixin, Base):
    """What a person sent with the form. `waiting` until they open the link in their email, and
    then `confirmed`, or `repeated` when they had applied for the job before. The resume's
    document takes this row's id."""

    __tablename__ = "careers_applications"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("token_hash"),
        CheckConstraint("status IN ('waiting', 'confirmed', 'repeated')", name="status"),
        CheckConstraint(
            "(status = 'waiting') = (confirmed_at IS NULL) "
            "AND (status = 'waiting') = (candidate_id IS NULL) "
            "AND (status = 'waiting') = (application_id IS NULL)",
            name="confirmed",
        ),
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
        Index("ix_careers_applications_job_id", "job_id"),
        Index("ix_careers_applications_application_id", "application_id", "created_at"),
        Index("ix_careers_applications_candidate_id", "candidate_id"),
        Index(
            "ix_careers_applications_expires_at",
            "expires_at",
            postgresql_where=sql_text("status = 'waiting'"),
        ),
    )

    job_id: Mapped[UUID]
    candidate_id: Mapped[UUID | None]
    application_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(Text, server_default="waiting")
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(CITEXT)
    phone: Mapped[str | None] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(Text)
    answers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=_ITEMS)
    """Each question as it was asked, with what they answered."""
    filename: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    blob_path: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime]
    confirmed_at: Mapped[datetime | None]
    delivery_id: Mapped[UUID | None]
    """The email that asked them to confirm; it goes when an unconfirmed application goes."""
    future_jobs: Mapped[bool] = mapped_column(Boolean, server_default=false())
    """Whether they agreed to be considered for later jobs too: a choice of its own."""
    consent: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=_NOTHING)
    """What they agreed to, and the version of each policy that was linked there."""
    ip: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
