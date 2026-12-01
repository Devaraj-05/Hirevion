"""Organisation logos (D5-4b SP-22; ADR-0060)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, LargeBinary, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

LOGO_TYPES = ("image/png", "image/jpeg", "image/webp")
LOGO_MAX_BYTES = 262_144


class BrandLogo(IdMixin, TenantMixin, Base):
    """A logo image, kept by its SHA-256; the organisation's settings name the current one."""

    __tablename__ = "brand_logos"
    __table_args__ = (
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        CheckConstraint(
            "content_type IN ('image/png', 'image/jpeg', 'image/webp')", name="content_type"
        ),
        CheckConstraint("octet_length(data) BETWEEN 1 AND 262144", name="size"),
        Index("ux_brand_logos_organization_sha256", "organization_id", "sha256", unique=True),
        Index("ix_brand_logos_sha256", "sha256"),
    )

    sha256: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
