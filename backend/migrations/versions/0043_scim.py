"""SCIM 2.0 provisioning (D4-4 SP-19; ADR-0101).

- `scim_users`: what the organisation's identity provider last said about an account, as sent;
  `deleted_at` marks an account it removed (disabled, and gone from SCIM).
- `scim_groups` and `scim_group_members`: its groups and their members (accounts only).
- `scim_domain_owner(citext)`: the organisation that verified an email domain, whichever it is,
  so an organisation can't provision accounts in another's verified domain.

The SCIM token is an API key (`api_keys`) with the `scim` scope, so it needs no table.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, AUTH_ROLE

revision: str = "0043"
down_revision: str | Sequence[str] | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("scim_users", "scim_groups", "scim_group_members")
FUNCTION = "scim_domain_owner(citext)"
FUNCTION_SQL = """
CREATE FUNCTION scim_domain_owner(p_domain citext)
RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT organization_id FROM verified_domains
    WHERE domain = p_domain AND verified_at IS NOT NULL
$$
"""


def _ts(name: str, *, nullable: bool = False) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def _organization(table: str) -> list[Any]:
    return [
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_organization_id_organizations"),
        ),
    ]


def _user(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["users.organization_id", "users.id"],
        name=op.f(f"fk_{table}_organization_id_user_id_users"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        "scim_users",
        *_organization("scim_users"),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("user_name", postgresql.CITEXT(), nullable=False),
        sa.Column("formatted", sa.Text(), nullable=True),
        sa.Column("given_name", sa.Text(), nullable=True),
        sa.Column("family_name", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=True),
        sa.Column(
            "emails",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        _ts("deleted_at", nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        _user("scim_users"),
        sa.CheckConstraint(
            "length(user_name) BETWEEN 1 AND 256", name=op.f("ck_scim_users_user_name")
        ),
        sa.CheckConstraint("jsonb_typeof(emails) = 'array'", name=op.f("ck_scim_users_emails")),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_scim_users")),
    )
    op.create_index(op.f("ix_scim_users_organization_id"), "scim_users", ["organization_id"])
    op.create_index(
        "ux_scim_users_user_name",
        "scim_users",
        ["organization_id", "user_name"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_scim_users_external_id", "scim_users", ["organization_id", "external_id"])

    op.create_table(
        "scim_groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_organization("scim_groups"),
        sa.Column("display_name", postgresql.CITEXT(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint(
            "length(display_name) BETWEEN 1 AND 256", name=op.f("ck_scim_groups_display_name")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scim_groups")),
        sa.UniqueConstraint(
            "organization_id",
            "display_name",
            name=op.f("uq_scim_groups_organization_id_display_name"),
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_scim_groups_organization_id_id")
        ),
    )
    op.create_index(op.f("ix_scim_groups_organization_id"), "scim_groups", ["organization_id"])
    op.create_index("ix_scim_groups_external_id", "scim_groups", ["organization_id", "external_id"])

    op.create_table(
        "scim_group_members",
        *_organization("scim_group_members"),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        # The order members were added in, which they read back in.
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        _ts("created_at"),
        sa.ForeignKeyConstraint(
            ["organization_id", "group_id"],
            ["scim_groups.organization_id", "scim_groups.id"],
            name=op.f("fk_scim_group_members_organization_id_group_id_scim_groups"),
            ondelete="CASCADE",
        ),
        _user("scim_group_members"),
        sa.PrimaryKeyConstraint("group_id", "user_id", name=op.f("pk_scim_group_members")),
    )
    op.create_index(
        op.f("ix_scim_group_members_organization_id"), "scim_group_members", ["organization_id"]
    )
    op.create_index("ix_scim_group_members_user_id", "scim_group_members", ["user_id"])

    for table in TABLES:
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))

    op.execute(FUNCTION_SQL)
    op.execute(f"ALTER FUNCTION {FUNCTION} OWNER TO {AUTH_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}")
    for table in reversed(TABLES):
        op.drop_table(table)
