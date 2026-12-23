"""How the job went for those who were hired (C9, audit Q32; ADR-0133).

One row for each application a recruiter chose an outcome for. The resume scores are compared
with it on the figures page; nothing else reads it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0056"
down_revision: str | Sequence[str] | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "application_outcomes"
OUTCOMES = ("not_started", "left_early", "below", "as_expected", "above")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("recorded_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"outcome IN ({', '.join(repr(one) for one in OUTCOMES)})",
            name=op.f(f"ck_{TABLE}_outcome"),
        ),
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
        sa.ForeignKeyConstraint(
            ["organization_id", "recorded_by"],
            ["users.organization_id", "users.id"],
            name=op.f(f"fk_{TABLE}_organization_id_recorded_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint(
            "organization_id",
            "application_id",
            name=op.f(f"uq_{TABLE}_organization_id_application_id"),
        ),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE", "DELETE"]))


def downgrade() -> None:
    op.drop_table(TABLE)
