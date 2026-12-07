from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin, TimestampMixin

USER_STATUSES = ("invited", "active", "disabled")
# `organization`: everything their permissions allow; `teams`: only their teams' work, or their
# own (ADR-0014, `hirevion_core.access.scope`).
ACCESS_SCOPES = ("organization", "teams", "own")


class User(IdMixin, TenantMixin, TimestampMixin, Base):
    """A recruiter-side account. It belongs to one organisation; its email is unique across the
    platform (case-insensitive). `invited` users have no password yet."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('invited', 'active', 'disabled')", name="status"),
        CheckConstraint("access_scope IN ('organization', 'teams', 'own')", name="access_scope"),
        # The target of the composite (organization_id, user_id) foreign keys.
        UniqueConstraint("organization_id", "id"),
    )

    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(Text, server_default="en-IN")
    status: Mapped[str] = mapped_column(Text, server_default="invited")
    password_hash: Mapped[str | None] = mapped_column(Text)
    email_verified_at: Mapped[datetime | None]
    password_changed_at: Mapped[datetime | None]
    access_scope: Mapped[str] = mapped_column(Text, server_default="organization")
    # Two-step sign-in (D4-1, ADR-0086): the TOTP secret sealed under HV_MFA_KEY, when it was
    # confirmed (null while a set-up awaits its first code), and the last step used, so a code
    # can't be used twice.
    totp_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    totp_enabled_at: Mapped[datetime | None]
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)


class MfaRecoveryCode(IdMixin, TenantMixin, Base):
    """A recovery code for two-step sign-in (D4-1): only its SHA-256 is stored; it works once."""

    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (
        CheckConstraint("octet_length(code_hash) = 32", name="code_hash"),
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("user_id", "code_hash"),
        Index("ix_mfa_recovery_codes_user_id", "user_id"),
    )

    user_id: Mapped[UUID]
    code_hash: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    used_at: Mapped[datetime | None]
