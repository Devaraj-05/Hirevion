"""Single sign-on (D4-2 and D4-3 SP-19; ADR-0087, ADR-0100): an organisation's connection to
its identity provider (OIDC or SAML 2.0), the email domains it has proved it owns, and the
provider accounts linked to its users."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin

PROTOCOLS = ("oidc", "saml")
PROVIDERS = ("entra", "oidc", "saml")


class SsoConnection(IdMixin, TenantMixin, Base):
    """One per organisation. OIDC: the client secret is sealed under `HV_SSO_KEY` with the
    connection's id as associated data. SAML: `issuer` is the provider's entity ID, `sso_url`
    its HTTP-Redirect sign-in URL, and `certificates` the one to three it signs with."""

    __tablename__ = "sso_connections"
    __table_args__ = (
        CheckConstraint("protocol IN ('oidc', 'saml')", name="protocol"),
        CheckConstraint("provider IN ('entra', 'oidc', 'saml')", name="provider"),
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name"),
        CheckConstraint("provider <> 'entra' OR tenant_id IS NOT NULL", name="entra_tenant"),
        CheckConstraint("(protocol = 'saml') = (provider = 'saml')", name="protocol_provider"),
        CheckConstraint(
            "protocol <> 'oidc' OR (client_id IS NOT NULL AND client_secret IS NOT NULL)",
            name="oidc_client",
        ),
        CheckConstraint(
            "protocol <> 'saml' OR (sso_url IS NOT NULL AND certificates IS NOT NULL "
            "AND cardinality(certificates) BETWEEN 1 AND 3)",
            name="saml_provider",
        ),
        UniqueConstraint("organization_id"),
        Index("ix_sso_connections_default_role_id", "default_role_id"),
    )

    protocol: Mapped[str] = mapped_column(Text, server_default="oidc")
    provider: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    issuer: Mapped[str] = mapped_column(Text)
    tenant_id: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[str | None] = mapped_column(Text)
    client_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    sso_url: Mapped[str | None] = mapped_column(Text)
    certificates: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    email_attribute: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(server_default=sql_text("true"))
    jit_enabled: Mapped[bool] = mapped_column(server_default=sql_text("true"))
    default_role_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("roles.id", ondelete="SET NULL")
    )
    role_claim: Mapped[str | None] = mapped_column(Text)
    # A value of `role_claim` → the id of one of this organisation's roles.
    role_mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class VerifiedDomain(IdMixin, TenantMixin, Base):
    """An email domain the organisation claims; verified once a DNS TXT record proves it. A
    domain is verified by one organisation at most."""

    __tablename__ = "verified_domains"
    __table_args__ = (
        CheckConstraint(
            "domain ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' "
            "AND length(domain) <= 253",
            name="domain",
        ),
        UniqueConstraint("organization_id", "domain"),
        Index(
            "ux_verified_domains_domain",
            "domain",
            unique=True,
            postgresql_where=sql_text("verified_at IS NOT NULL"),
        ),
    )

    domain: Mapped[str] = mapped_column(CITEXT)
    verification_token: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[datetime | None]
    created_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SsoIdentity(IdMixin, TenantMixin, Base):
    """A provider account (the connection's `sub`) linked to one of the organisation's users."""

    __tablename__ = "sso_identities"
    __table_args__ = (
        CheckConstraint("length(subject) BETWEEN 1 AND 255", name="subject"),
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("connection_id", "subject"),
        UniqueConstraint("connection_id", "user_id"),
        Index("ix_sso_identities_user_id", "user_id"),
    )

    connection_id: Mapped[UUID] = mapped_column(
        ForeignKey("sso_connections.id", ondelete="CASCADE")
    )
    user_id: Mapped[UUID]
    subject: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_signed_in_at: Mapped[datetime | None]


__all__ = ["PROTOCOLS", "PROVIDERS", "SsoConnection", "SsoIdentity", "VerifiedDomain"]
