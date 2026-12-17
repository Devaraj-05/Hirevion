"""Passkeys (D4-5 SP-19; ADR-0102): a user's WebAuthn credentials. Only the public key is kept;
the credential ID is unique on the platform, since a sign-in without a username finds the account
by it (`auth_passkey_lookup`)."""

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

DEVICE_TYPES = ("single_device", "multi_device")


class Passkey(IdMixin, TenantMixin, Base):
    __tablename__ = "passkeys"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name"),
        CheckConstraint("octet_length(credential_id) BETWEEN 16 AND 1023", name="credential_id"),
        CheckConstraint("device_type IN ('single_device', 'multi_device')", name="device_type"),
        CheckConstraint("sign_count >= 0", name="sign_count"),
        Index("ux_passkeys_credential_id", "credential_id", unique=True),
        Index("ix_passkeys_user_id", "user_id"),
    )

    user_id: Mapped[UUID]
    credential_id: Mapped[bytes] = mapped_column(LargeBinary)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    transports: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    aaguid: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    # Synced passkeys (multi_device) live in a password manager or a platform account.
    device_type: Mapped[str] = mapped_column(Text)
    backed_up: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime | None]
