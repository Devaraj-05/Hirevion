"""Each job has its own rounds (Q36; ADR-0124).

- **`job_rounds`:** a job's rounds in order. One people are or were in is archived, never deleted.
- **`round_moves`:** every move of a candidate between rounds: who, when and why. Never changed.
- **`applications.round_id`:** where the candidate stands; null until someone places them.
- **`hiring_inputs.round_id`, `interviews.round_id`:** which round a person's notes and scores, or
  an interview, belong to.
- **`organization_settings.hiring_rounds`:** the rounds a new job starts with.

Nothing changes for the jobs there are: they have no rounds until someone sets them up.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0050"
down_revision: str | Sequence[str] | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROUNDS, MOVES = "job_rounds", "round_moves"
KINDS = ("ai_interview", "live_interview", "assessment", "hr", "other")
NOW = sa.text("now()")


def _tenant(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _belongs(table: str, column: str, to: str, *, cascade: bool = False) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{to}.organization_id", f"{to}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{to}"),
        ondelete="CASCADE" if cascade else None,
    )


def _moment(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=NOW, nullable=False)


def upgrade() -> None:
    op.create_table(
        ROUNDS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        _moment("created_at"),
        _moment("updated_at"),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("instructions", sa.Text(), server_default="", nullable=False),
        sa.Column("interview_template_id", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            f"kind IN ({', '.join(repr(kind) for kind in KINDS)})", name=op.f(f"ck_{ROUNDS}_kind")
        ),
        sa.CheckConstraint("length(btrim(name)) > 0", name=op.f(f"ck_{ROUNDS}_name")),
        sa.CheckConstraint(
            "interview_template_id IS NULL OR kind = 'ai_interview'",
            name=op.f(f"ck_{ROUNDS}_template"),
        ),
        _tenant(ROUNDS),
        _belongs(ROUNDS, "job_id", "jobs", cascade=True),
        _belongs(ROUNDS, "owner_id", "users"),
        _belongs(ROUNDS, "interview_template_id", "interview_templates"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ROUNDS}")),
        sa.UniqueConstraint("organization_id", "id", name=op.f(f"uq_{ROUNDS}_organization_id_id")),
    )
    op.create_index(
        f"uq_{ROUNDS}_name",
        ROUNDS,
        ["job_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_index(f"ix_{ROUNDS}_job_id", ROUNDS, ["job_id", "position"])
    op.create_index(op.f(f"ix_{ROUNDS}_organization_id"), ROUNDS, ["organization_id"])
    for table in ("applications", "hiring_inputs", "interviews"):
        op.add_column(table, sa.Column("round_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_organization_id_round_id_{ROUNDS}"),
            table,
            ROUNDS,
            ["organization_id", "round_id"],
            ["organization_id", "id"],
        )
    op.create_index(
        "ix_applications_round_id",
        "applications",
        ["round_id"],
        postgresql_where=sa.text("round_id IS NOT NULL"),
    )
    op.create_table(
        MOVES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        # The moment itself, not its transaction's start: of two people moving someone at once, the
        # one who waited for the other comes second.
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("from_round_id", sa.Uuid(), nullable=True),
        sa.Column("to_round_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint("length(btrim(reason)) > 0", name=op.f(f"ck_{MOVES}_reason")),
        sa.CheckConstraint(
            "from_round_id IS DISTINCT FROM to_round_id", name=op.f(f"ck_{MOVES}_moved")
        ),
        _tenant(MOVES),
        _belongs(MOVES, "application_id", "applications", cascade=True),
        _belongs(MOVES, "from_round_id", ROUNDS),
        _belongs(MOVES, "to_round_id", ROUNDS),
        _belongs(MOVES, "actor_id", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{MOVES}")),
    )
    op.create_index(f"ix_{MOVES}_application_id", MOVES, ["application_id", "created_at"])
    op.create_index(op.f(f"ix_{MOVES}_organization_id"), MOVES, ["organization_id"])
    op.add_column(
        "organization_settings",
        sa.Column(
            "hiring_rounds",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    for table in (ROUNDS, MOVES):
        for statement in tenant_policy_sql(table):
            op.execute(statement)
    op.execute(grant_sql(ROUNDS, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql(MOVES, ["SELECT", "INSERT"]))


def downgrade() -> None:
    op.drop_column("organization_settings", "hiring_rounds")
    op.drop_table(MOVES)
    op.drop_index("ix_applications_round_id", table_name="applications")
    for table in ("interviews", "hiring_inputs", "applications"):
        op.drop_constraint(
            op.f(f"fk_{table}_organization_id_round_id_{ROUNDS}"), table, type_="foreignkey"
        )
        op.drop_column(table, "round_id")
    op.drop_table(ROUNDS)
