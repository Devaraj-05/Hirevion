"""Single sign-on with OpenID Connect (D4-2 SP-19; ADR-0087).

- `sso_connections`: an organisation's connection to its identity provider (one each), the
  client secret sealed under HV_SSO_KEY, and how new accounts get their roles.
- `verified_domains`: email domains an organisation claims, verified by a DNS TXT record; a
  domain is verified by one organisation at most.
- `sso_identities`: a provider account (the connection's `sub`) linked to a user.
- `auth_sso_for_domain(citext)`: home-realm discovery before anyone is signed in, so without a
  tenant: the organisation that verified the domain, and its enabled connection.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, AUTH_ROLE

revision: str = "0036"
down_revision: str | Sequence[str] | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("sso_connections", "verified_domains", "sso_identities")
DOMAIN_PATTERN = (
    "domain ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' "
    "AND length(domain) <= 253"
)
FUNCTION = "auth_sso_for_domain(citext)"
FUNCTION_SQL = """
CREATE FUNCTION auth_sso_for_domain(p_domain citext)
RETURNS TABLE (organization_id uuid, connection_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT d.organization_id, c.id
    FROM verified_domains d
    JOIN sso_connections c ON c.organization_id = d.organization_id AND c.enabled
    JOIN organizations o ON o.id = d.organization_id AND o.status = 'active'
    WHERE d.domain = p_domain AND d.verified_at IS NOT NULL
$$
"""


def _ts(name: str, *, nullable: bool = False) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def _tenant(table: str) -> list[Any]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "sso_connections",
        *_tenant("sso_connections"),
        sa.Column("protocol", sa.Text(), server_default="oidc", nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("client_secret", sa.LargeBinary(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("jit_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("default_role_id", sa.Uuid(), nullable=True),
        sa.Column("role_claim", sa.Text(), nullable=True),
        sa.Column(
            "role_mapping",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("protocol IN ('oidc')", name=op.f("ck_sso_connections_protocol")),
        sa.CheckConstraint(
            "provider IN ('entra', 'oidc')", name=op.f("ck_sso_connections_provider")
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_sso_connections_name")),
        sa.CheckConstraint(
            "provider <> 'entra' OR tenant_id IS NOT NULL",
            name=op.f("ck_sso_connections_entra_tenant"),
        ),
        sa.ForeignKeyConstraint(
            ["default_role_id"],
            ["roles.id"],
            name=op.f("fk_sso_connections_default_role_id_roles"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("organization_id", name=op.f("uq_sso_connections_organization_id")),
    )
    op.create_index(
        op.f("ix_sso_connections_organization_id"), "sso_connections", ["organization_id"]
    )
    op.create_index("ix_sso_connections_default_role_id", "sso_connections", ["default_role_id"])

    op.create_table(
        "verified_domains",
        *_tenant("verified_domains"),
        sa.Column("domain", postgresql.CITEXT(), nullable=False),
        sa.Column("verification_token", sa.Text(), nullable=False),
        _ts("verified_at", nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _ts("created_at"),
        sa.CheckConstraint(DOMAIN_PATTERN, name=op.f("ck_verified_domains_domain")),
        sa.UniqueConstraint(
            "organization_id", "domain", name=op.f("uq_verified_domains_organization_id_domain")
        ),
    )
    op.create_index(
        op.f("ix_verified_domains_organization_id"), "verified_domains", ["organization_id"]
    )
    op.create_index(
        "ux_verified_domains_domain",
        "verified_domains",
        ["domain"],
        unique=True,
        postgresql_where=sa.text("verified_at IS NOT NULL"),
    )

    op.create_table(
        "sso_identities",
        *_tenant("sso_identities"),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        _ts("created_at"),
        _ts("last_signed_in_at", nullable=True),
        sa.CheckConstraint(
            "length(subject) BETWEEN 1 AND 255", name=op.f("ck_sso_identities_subject")
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["sso_connections.id"],
            name=op.f("fk_sso_identities_connection_id_sso_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            name=op.f("fk_sso_identities_organization_id_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "connection_id", "subject", name=op.f("uq_sso_identities_connection_id_subject")
        ),
        sa.UniqueConstraint(
            "connection_id", "user_id", name=op.f("uq_sso_identities_connection_id_user_id")
        ),
    )
    op.create_index(
        op.f("ix_sso_identities_organization_id"), "sso_identities", ["organization_id"]
    )
    op.create_index("ix_sso_identities_user_id", "sso_identities", ["user_id"])

    for table in TABLES:
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))

    # The lookup role reads only what home-realm discovery needs (never the sealed secret).
    op.execute(
        f"GRANT SELECT (organization_id, domain, verified_at) ON verified_domains TO {AUTH_ROLE}"
    )
    op.execute(f"GRANT SELECT (id, organization_id, enabled) ON sso_connections TO {AUTH_ROLE}")
    for table in ("verified_domains", "sso_connections"):
        op.execute(
            f"CREATE POLICY {table}_auth_lookup ON {table} FOR SELECT TO {AUTH_ROLE} USING (true)"
        )
    op.execute(FUNCTION_SQL)
    op.execute(f"ALTER FUNCTION {FUNCTION} OWNER TO {AUTH_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}")
    for table in ("verified_domains", "sso_connections"):
        op.execute(f"DROP POLICY IF EXISTS {table}_auth_lookup ON {table}")
        op.execute(f"REVOKE ALL ON {table} FROM {AUTH_ROLE}")  # nosec B608
    for table in reversed(TABLES):
        op.drop_table(table)
