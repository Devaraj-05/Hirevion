"""Organisation API keys (D6-1 SP-20; ADR-0063).

- `api_keys`: a name, a public id shown in the key (`hv_<public_id>_<secret>`), the SHA-256 of
  the whole key (the key itself is never stored), its scopes, and when it was last used, expires
  and was revoked.
- `api_key_lookup(public_id)`: the key's organisation, hash, scopes and dates by its public id,
  so a request can be authenticated before its tenant is known (cross-tenant, like the
  scheduler's function); `api_key_touch(id)` records its use.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0031"
down_revision: str | Sequence[str] | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "api_keys"
LOOKUP = "api_key_lookup(text)"
TOUCH = "api_key_touch(uuid)"


def _ts(name: str, *, nullable: bool) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("public_id", sa.Text(), nullable=False),
        sa.Column("secret_hash", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _ts("created_at", nullable=False),
        _ts("last_used_at", nullable=True),
        _ts("expires_at", nullable=True),
        _ts("revoked_at", nullable=True),
        sa.Column("revoked_by", sa.Uuid(), nullable=True),
        sa.CheckConstraint("public_id ~ '^[0-9a-f]{12}$'", name=op.f(f"ck_{TABLE}_public_id")),
        sa.CheckConstraint("octet_length(secret_hash) = 32", name=op.f(f"ck_{TABLE}_hash")),
        sa.CheckConstraint("cardinality(scopes) >= 1", name=op.f(f"ck_{TABLE}_scopes")),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f(f"ck_{TABLE}_name")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    op.create_index(op.f(f"ux_{TABLE}_public_id"), TABLE, ["public_id"], unique=True)
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE"]))
    op.execute(
        """
CREATE FUNCTION api_key_lookup(p_public_id text)
RETURNS TABLE (
    id uuid, organization_id uuid, secret_hash bytea, scopes text[],
    expires_at timestamptz, revoked_at timestamptz, organization_active boolean
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT k.id, k.organization_id, k.secret_hash, k.scopes, k.expires_at, k.revoked_at,
           o.status = 'active'
    FROM api_keys k JOIN organizations o ON o.id = k.organization_id
    WHERE k.public_id = p_public_id
$$
"""
    )
    op.execute(
        """
CREATE FUNCTION api_key_touch(p_id uuid)
RETURNS void
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    UPDATE api_keys SET last_used_at = now()
    WHERE id = p_id AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')
$$
"""
    )
    for function in (LOOKUP, TOUCH):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {TOUCH}")
    op.execute(f"DROP FUNCTION {LOOKUP}")
    op.drop_table(TABLE)
