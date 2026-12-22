"""A candidate asks a person for help (C9, ADR-0116).

- **`help_requests`:** one conversation per request, at most one open per interview.
- **`help_messages`:** what the candidate and the hiring team wrote in it, never changed.

Both go with their interview, and after the organisation's own retention time.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0048"
down_revision: str | Sequence[str] | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REQUESTS, MESSAGES = "help_requests", "help_messages"
REASONS = ("sound", "camera", "computer", "interview", "other")
SIDES = ("candidate", "team")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _tenant(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _belongs(table: str, column: str, to: str, *, cascade: bool) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{to}.organization_id", f"{to}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{to}"),
        ondelete="CASCADE" if cascade else None,
    )


def upgrade() -> None:
    op.create_table(
        REQUESTS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("interview_status", sa.Text(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seen_by", sa.Uuid(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Text(), nullable=True),
        sa.CheckConstraint(_in("reason", REASONS), name=op.f(f"ck_{REQUESTS}_reason")),
        sa.CheckConstraint(
            f"closed_by IS NULL OR {_in('closed_by', SIDES)}",
            name=op.f(f"ck_{REQUESTS}_closed_by"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(closed_at, closed_by) IN (0, 2)", name=op.f(f"ck_{REQUESTS}_closed")
        ),
        sa.CheckConstraint(
            "num_nonnulls(seen_at, seen_by) IN (0, 2)", name=op.f(f"ck_{REQUESTS}_seen")
        ),
        _tenant(REQUESTS),
        _belongs(REQUESTS, "interview_id", "interviews", cascade=True),
        _belongs(REQUESTS, "seen_by", "users", cascade=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REQUESTS}")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f(f"uq_{REQUESTS}_organization_id_id")
        ),
    )
    unfinished = sa.text("closed_at IS NULL")
    op.create_index(
        f"uq_{REQUESTS}_open", REQUESTS, ["interview_id"], unique=True, postgresql_where=unfinished
    )
    op.create_index(f"ix_{REQUESTS}_interview_id", REQUESTS, ["interview_id", "created_at"])
    op.create_index(
        f"ix_{REQUESTS}_waiting",
        REQUESTS,
        ["organization_id", "created_at"],
        postgresql_where=unfinished,
    )
    op.create_index(op.f(f"ix_{REQUESTS}_organization_id"), REQUESTS, ["organization_id"])
    op.create_table(
        MESSAGES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sender", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint(_in("sender", SIDES), name=op.f(f"ck_{MESSAGES}_sender")),
        sa.CheckConstraint(
            "(sender = 'team') = (user_id IS NOT NULL)", name=op.f(f"ck_{MESSAGES}_user")
        ),
        sa.CheckConstraint("length(btrim(text)) > 0", name=op.f(f"ck_{MESSAGES}_text")),
        _tenant(MESSAGES),
        _belongs(MESSAGES, "request_id", REQUESTS, cascade=True),
        _belongs(MESSAGES, "interview_id", "interviews", cascade=True),
        _belongs(MESSAGES, "user_id", "users", cascade=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{MESSAGES}")),
    )
    op.create_index(f"ix_{MESSAGES}_request_id", MESSAGES, ["request_id", "created_at"])
    op.create_index(op.f(f"ix_{MESSAGES}_organization_id"), MESSAGES, ["organization_id"])
    for table in (REQUESTS, MESSAGES):
        for statement in tenant_policy_sql(table):
            op.execute(statement)
    op.execute(grant_sql(REQUESTS, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql(MESSAGES, ["SELECT", "INSERT"]))


def downgrade() -> None:
    op.drop_table(MESSAGES)
    op.drop_table(REQUESTS)
