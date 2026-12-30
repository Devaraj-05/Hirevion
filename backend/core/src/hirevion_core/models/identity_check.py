"""Whether the person in an interview is the candidate, compared by a person (Q124; ADR-0162).

The pictures are encrypted files; these rows say only where each one is, when it was taken and
what the candidate's computer measured of its light and sharpness. Nothing here describes a face
or holds a number from an ID, and nothing reads these tables but the comparison's own screen.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

IDENTITY_MODES = ("photo", "photo_and_id")
IDENTITY_OUTCOMES = ("same_person", "not_sure", "different_person")
IDENTITY_METHODS = ("photos", "another_way")
IDENTITY_PHOTO_KINDS = ("face", "document", "start", "middle", "end")
# In the order they are offered: an Aadhaar card last, and only where the organisation allows it.
IDENTITY_DOCUMENTS = ("driving_licence", "voter_id", "pan_card", "passport", "other", "aadhaar")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class IdentityCheck(IdMixin, TenantMixin, Base):
    """One interview's check: made with the first picture, or when another way is chosen."""

    __tablename__ = "identity_checks"
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("interview_id"),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "decided_by"], ["users.organization_id", "users.id"]
        ),
        CheckConstraint(_in("mode", IDENTITY_MODES), name="mode"),
        CheckConstraint(f"outcome IS NULL OR {_in('outcome', IDENTITY_OUTCOMES)}", name="outcome"),
        CheckConstraint(f"method IS NULL OR {_in('method', IDENTITY_METHODS)}", name="method"),
        CheckConstraint(
            "num_nonnulls(outcome, method, decided_by, decided_at) IN (0, 4)", name="decided"
        ),
    )

    interview_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    mode: Mapped[str] = mapped_column(Text)
    other_way_at: Mapped[datetime | None]
    """When the candidate asked, at the photo step, to show who they are to a person instead."""
    outcome: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str] = mapped_column(Text, server_default="")
    decided_by: Mapped[UUID | None]
    decided_at: Mapped[datetime | None]
    photos_deleted_at: Mapped[datetime | None]


class IdentityPhoto(IdMixin, TenantMixin, Base):
    __tablename__ = "identity_photos"
    __table_args__ = (
        UniqueConstraint("check_id", "kind"),
        ForeignKeyConstraint(
            ["organization_id", "check_id"],
            ["identity_checks.organization_id", "identity_checks.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_in("kind", IDENTITY_PHOTO_KINDS), name="kind"),
        CheckConstraint(
            "(kind = 'document') = (document_type IS NOT NULL) "
            "AND (kind = 'document') = (covered IS NOT NULL)",
            name="document",
        ),
        CheckConstraint(
            f"document_type IS NULL OR {_in('document_type', IDENTITY_DOCUMENTS)}",
            name="document_type",
        ),
        CheckConstraint("document_type IS DISTINCT FROM 'aadhaar' OR covered", name="aadhaar"),
        CheckConstraint("bytes > 0", name="bytes"),
    )

    check_id: Mapped[UUID]
    interview_id: Mapped[UUID] = mapped_column(index=True)
    """Whose data it is: a person's export and erasure go by this (ADR-0056)."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    kind: Mapped[str] = mapped_column(Text)
    document_type: Mapped[str | None] = mapped_column(Text)
    covered: Mapped[bool | None] = mapped_column(Boolean)
    """Whether the candidate covered the ID's number before it left their computer."""
    blob_path: Mapped[str] = mapped_column(Text)
    bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    quality: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
