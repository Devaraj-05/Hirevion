"""SCIM 2.0 provisioning (D4-4 SP-19; ADR-0101).

- `scim_users`: what the organisation's identity provider last said about an account over SCIM,
  kept as it was sent so it reads back the same. An account SCIM never touched has no row. A
  DELETE marks the row deleted: the account is disabled and SCIM no longer sees it.
- `scim_groups` and `scim_group_members`: the provider's groups and their members (accounts
  only). Mapped groups give their members roles (`identity/scim/roles.py`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin


class ScimUser(TenantMixin, Base):
    __tablename__ = "scim_users"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("length(user_name) BETWEEN 1 AND 256", name="user_name"),
        CheckConstraint("jsonb_typeof(emails) = 'array'", name="emails"),
        Index(
            "ux_scim_users_user_name",
            "organization_id",
            "user_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_scim_users_external_id", "organization_id", "external_id"),
    )

    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    external_id: Mapped[str | None] = mapped_column(Text)
    user_name: Mapped[str] = mapped_column(CITEXT)
    formatted: Mapped[str | None] = mapped_column(Text)
    given_name: Mapped[str | None] = mapped_column(Text)
    family_name: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    # The provider's `active`: null when it never set it or removed it. The account's status
    # follows every true or false it sends.
    active: Mapped[bool | None]
    emails: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ScimGroup(IdMixin, TenantMixin, Base):
    __tablename__ = "scim_groups"
    __table_args__ = (
        UniqueConstraint("organization_id", "display_name"),
        # The target of the members' composite foreign key.
        UniqueConstraint("organization_id", "id"),
        CheckConstraint("length(display_name) BETWEEN 1 AND 256", name="display_name"),
        Index("ix_scim_groups_external_id", "organization_id", "external_id"),
    )

    display_name: Mapped[str] = mapped_column(CITEXT)
    external_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ScimGroupMember(TenantMixin, Base):
    __tablename__ = "scim_group_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "group_id"],
            ["scim_groups.organization_id", "scim_groups.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            ondelete="CASCADE",
        ),
        Index("ix_scim_group_members_user_id", "user_id"),
    )

    group_id: Mapped[UUID] = mapped_column(primary_key=True)
    # The order members were added in, which they read back in.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
