"""Passkeys (D4-5 SP-19; ADR-0102).

- `passkeys`: a user's WebAuthn credentials: the credential ID (unique on the platform), the
  public key, the signature counter, transports, AAGUID, whether it is synced, and its name.
- `auth_passkey_lookup(bytea)`: a sign-in without a username has no tenant yet, so the credential
  is found across organisations, with its account's and organisation's status.

The SSO-only mode needs no schema: it is `organization_settings.security.sso_only`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0044"
down_revision: str | Sequence[str] | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "passkeys"
LOOKUP = "auth_passkey_lookup(bytea)"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("credential_id", sa.LargeBinary(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "transports",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("aaguid", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("device_type", sa.Text(), nullable=False),
        sa.Column("backed_up", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_passkeys_name")),
        sa.CheckConstraint(
            "octet_length(credential_id) BETWEEN 16 AND 1023",
            name=op.f("ck_passkeys_credential_id"),
        ),
        sa.CheckConstraint(
            "device_type IN ('single_device', 'multi_device')",
            name=op.f("ck_passkeys_device_type"),
        ),
        sa.CheckConstraint("sign_count >= 0", name=op.f("ck_passkeys_sign_count")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_passkeys_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            name=op.f("fk_passkeys_organization_id_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passkeys")),
    )
    op.create_index(op.f("ix_passkeys_organization_id"), TABLE, ["organization_id"])
    op.create_index("ux_passkeys_credential_id", TABLE, ["credential_id"], unique=True)
    op.create_index("ix_passkeys_user_id", TABLE, ["user_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(
        """
CREATE FUNCTION auth_passkey_lookup(p_credential_id bytea)
RETURNS TABLE (
    id uuid, organization_id uuid, user_id uuid, public_key bytea, sign_count bigint,
    user_status text, organization_status text
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT p.id, p.organization_id, p.user_id, p.public_key, p.sign_count, u.status, o.status
    FROM passkeys p
    JOIN users u ON u.id = p.user_id
    JOIN organizations o ON o.id = p.organization_id
    WHERE p.credential_id = p_credential_id
$$
"""
    )
    op.execute(f"REVOKE ALL ON FUNCTION {LOOKUP} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {LOOKUP} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {LOOKUP}")
    op.drop_table(TABLE)
