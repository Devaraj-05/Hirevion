"""The eligibility engine (C8-37; ADR-0095).

- `screening_results.eligibility`: each requirement and gate skill as the resume showed it, with
  the overall; null for results made before. The app may update this column and `knockouts`
  (the failed gates), and nothing else, to fill them in when a result made before is reused: the
  score and its evidence stay as they were made.
- `requirement_verifications`: a recruiter's word on one of an application's requirements (met or
  not, and why), one per application and item key, kept apart from the results so it holds across
  new ones.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, identifier, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0039"
down_revision: str | Sequence[str] | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "requirement_verifications"


def _timestamp(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.add_column(
        "screening_results",
        sa.Column("eligibility", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.execute(
        f"GRANT UPDATE (eligibility, knockouts) ON screening_results TO {identifier(APP_ROLE)}"
    )
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("verified_by", sa.Uuid(), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint("status IN ('pass', 'fail')", name=op.f(f"ck_{TABLE}_status")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "application_id"],
            ["applications.organization_id", "applications.id"],
            name=op.f(f"fk_{TABLE}_organization_id_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint(
            "organization_id",
            "application_id",
            "key",
            name=op.f(f"uq_{TABLE}_organization_id_application_id_key"),
        ),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    op.create_index(op.f(f"ix_{TABLE}_application_id"), TABLE, ["application_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE", "DELETE"]))


def downgrade() -> None:
    op.drop_index(op.f(f"ix_{TABLE}_application_id"), table_name=TABLE)
    op.drop_index(op.f(f"ix_{TABLE}_organization_id"), table_name=TABLE)
    op.drop_table(TABLE)
    op.execute(
        f"REVOKE UPDATE (eligibility, knockouts) ON screening_results FROM {identifier(APP_ROLE)}"
    )
    op.drop_column("screening_results", "eligibility")
