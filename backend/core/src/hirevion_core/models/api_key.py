"""Organisation API keys (D6-1 SP-20; ADR-0063)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, LargeBinary, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin


class ApiKey(IdMixin, TenantMixin, Base):
    """A key the organisation's systems call the public API with; only its hash is kept."""

    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("public_id ~ '^[0-9a-f]{12}$'", name="public_id"),
        CheckConstraint("octet_length(secret_hash) = 32", name="hash"),
        CheckConstraint("cardinality(scopes) >= 1", name="scopes"),
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name"),
        Index("ux_api_keys_public_id", "public_id", unique=True),
    )

    name: Mapped[str] = mapped_column(Text)
    public_id: Mapped[str] = mapped_column(Text)
    secret_hash: Mapped[bytes] = mapped_column(LargeBinary)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[UUID | None]
