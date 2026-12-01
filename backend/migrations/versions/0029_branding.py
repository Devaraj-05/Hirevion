"""Branding (D5-4b SP-22; ADR-0060).

- `organization_settings.branding`: the name candidates see, the accent colour and the current
  logo's SHA-256.
- `brand_logos`: the logo images (PNG, JPEG or WebP, 256 KiB at most), per organisation.
- `brand_logo(sha)`: the current logo of an active organisation, by its hash, for the public
  logo URL that emails and candidate pages load (cross-tenant, like the scheduler's function).
  Only a logo that is some active organisation's current one is ever returned.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0029"
down_revision: str | Sequence[str] | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "brand_logos"
FUNCTION = "brand_logo(text)"


def _ts(name: str) -> sa.Column[datetime]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column(
            "branding",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _ts("created_at"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f(f"ck_{TABLE}_sha256")),
        sa.CheckConstraint(
            "content_type IN ('image/png', 'image/jpeg', 'image/webp')",
            name=op.f(f"ck_{TABLE}_content_type"),
        ),
        sa.CheckConstraint(
            "octet_length(data) BETWEEN 1 AND 262144", name=op.f(f"ck_{TABLE}_size")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    op.create_index(
        op.f(f"ux_{TABLE}_organization_sha256"), TABLE, ["organization_id", "sha256"], unique=True
    )
    # The public logo lookup goes by hash alone.
    op.create_index(op.f(f"ix_{TABLE}_sha256"), TABLE, ["sha256"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "DELETE"]))
    op.execute(
        """
CREATE FUNCTION brand_logo(p_sha256 text)
RETURNS TABLE (content_type text, data bytea)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT l.content_type, l.data
    FROM brand_logos l
    JOIN organization_settings s ON s.organization_id = l.organization_id
    JOIN organizations o ON o.id = l.organization_id
    WHERE l.sha256 = p_sha256
      AND s.branding ->> 'logo_sha256' = p_sha256
      AND o.status = 'active'
    LIMIT 1
$$
"""
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.drop_table(TABLE)
    op.drop_column("organization_settings", "branding")
