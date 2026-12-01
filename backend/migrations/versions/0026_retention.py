"""Retention, legal holds and data-subject erasure (D5-1 SP-22; PRD §84, §83; ADR-0056).

- `organization_settings.retention`: each §84 class's days, set by an organisation admin.
- `legal_holds`: a candidate or an interview kept from retention and erasure until released.
- DELETE, granted only where the retention sweep or an erasure removes rows: recordings and
  their segments, proctoring events and evidence, stored report files, the candidate's documents
  (their keys don't cascade) and candidates (the rest of a candidate's data goes with them by
  the existing ON DELETE CASCADE keys).
- One active hold per subject: a unique partial index.
- `retention_organizations()`: the active organisations, for the daily sweep (cross-tenant,
  like the scheduler's function).
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0026"
down_revision: str | Sequence[str] | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "legal_holds"
SUBJECTS = ("candidate", "interview")
DELETABLE = (
    "recordings",
    "recording_segments",
    "proctor_events",
    "proctor_evidence",
    "report_exports",
    "documents",
    "candidates",
)
FUNCTION = "retention_organizations()"


def _ts(name: str, *, nullable: bool = False) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column(
            "retention",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("placed_by", sa.Uuid(), nullable=True),
        _ts("created_at"),
        sa.Column("released_by", sa.Uuid(), nullable=True),
        _ts("released_at", nullable=True),
        sa.Column("release_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            f"subject_type IN ({', '.join(repr(s) for s in SUBJECTS)})",
            name=op.f(f"ck_{TABLE}_subject_type"),
        ),
        sa.CheckConstraint("length(reason) BETWEEN 1 AND 1000", name=op.f(f"ck_{TABLE}_reason")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(
        op.f(f"ix_{TABLE}_subject"), TABLE, ["organization_id", "subject_type", "subject_id"]
    )
    # One active hold per subject, enforced by the database (two admins at once can't race).
    op.create_index(
        op.f(f"ux_{TABLE}_active"),
        TABLE,
        ["organization_id", "subject_type", "subject_id"],
        unique=True,
        postgresql_where=sa.text("released_at IS NULL"),
    )
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE"]))
    for table in DELETABLE:
        op.execute(grant_sql(table, ["DELETE"]))
    op.execute(
        """
CREATE FUNCTION retention_organizations()
RETURNS TABLE (organization_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT o.id FROM organizations o WHERE o.status = 'active' ORDER BY o.id
$$
"""
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    for table in DELETABLE:
        op.execute(f"REVOKE DELETE ON {table} FROM {APP_ROLE}")
    op.drop_table(TABLE)
    op.drop_column("organization_settings", "retention")
