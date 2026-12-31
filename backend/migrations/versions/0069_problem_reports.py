"""Technical problems that candidates report (SP-23; ADR-0174).

- **`problem_reports`:** what a candidate sent from the interview app, with their agreement: a
  note, the app's log with personal data removed, and the versions of the app and of Windows.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0069"
down_revision: str | Sequence[str] | None = "0068"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "problem_reports"


def _text(name: str, *, default: str | None = None) -> sa.Column[str]:
    return sa.Column(name, sa.Text(), server_default=default, nullable=False)


def _check(name: str, rule: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{TABLE}_{name}"))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        _text("interview_status"),
        _text("client"),
        _text("app_version"),
        _text("os"),
        _text("note", default=""),
        _text("log", default=""),
        sa.Column("shortened", sa.Boolean(), nullable=False),
        _text("agreed_to"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        _check("client", "client IN ('app', 'browser')"),
        _check("number", "number > 0"),
        _check("log", "length(log) <= 200000"),
        _check("agreed_to", "agreed_to <> ''"),
        _check("closed", "num_nonnulls(closed_at, closed_by) IN (0, 2)"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            name=op.f(f"fk_{TABLE}_organization_id_interview_id_interviews"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "closed_by"],
            ["users.organization_id", "users.id"],
            name=op.f(f"fk_{TABLE}_organization_id_closed_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("organization_id", "id", name=op.f(f"uq_{TABLE}_organization_id_id")),
        sa.UniqueConstraint("interview_id", "number", name=op.f(f"uq_{TABLE}_interview_id_number")),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE", "DELETE"]))


def downgrade() -> None:
    op.drop_table(TABLE)
