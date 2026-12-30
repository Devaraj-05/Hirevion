"""Notifications and their preferences (C9, Q115; ADR-0152).

- **`notifications`:** one thing one person should know. It holds what it is about as ids and no
  text, name or score: whoever reads it is shown those as they may see them at that moment.
  Repeats while it is unread are counted on the same row.
- **`notification_settings`:** what each person wants to hear about and how, their quiet hours and
  when their daily summary comes. Nobody has a row until they change something.
- **`candidate_update_marks`:** until when a candidate has seen their own updates in the portal.
- **`scheduler_due_notifications`:** whose email is due, in every organisation. It belongs to
  `hirevion_scheduler` and gives back ids only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0064"
down_revision: str | Sequence[str] | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOTIFICATIONS, SETTINGS = "notifications", "notification_settings"
MARKS = "candidate_update_marks"
TABLES = (NOTIFICATIONS, SETTINGS, MARKS)

DUE = "scheduler_due_notifications(timestamptz, integer)"
DUE_SQL = """
CREATE FUNCTION scheduler_due_notifications(p_now timestamptz, p_limit integer)
RETURNS TABLE (organization_id uuid, user_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT n.organization_id, n.user_id
    FROM notifications n
    JOIN organizations o ON o.id = n.organization_id AND o.status = 'active'
    WHERE n.email_due_at <= p_now
    GROUP BY n.organization_id, n.user_id
    ORDER BY min(n.email_due_at)
    LIMIT least(greatest(p_limit, 0), 1000)
$$
"""


def _id(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _when(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _maybe(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _json(name: str) -> sa.Column[object]:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'::jsonb"),
        nullable=False,
    )


def _check(table: str, name: str, rule: str) -> sa.Constraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def _organization(table: str) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _belongs(table: str, column: str, other: str) -> sa.Constraint:
    """The row goes with what it is about."""
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{other}.organization_id", f"{other}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{other}"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        NOTIFICATIONS,
        _id("id"),
        _id("organization_id"),
        _id("user_id"),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _id("job_id", nullable=True),
        _id("interview_id", nullable=True),
        _id("candidate_id", nullable=True),
        _json("data"),
        sa.Column("in_app", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _when("first_at"),
        _when("last_at"),
        _maybe("read_at"),
        _maybe("email_due_at"),
        _maybe("emailed_at"),
        _check(NOTIFICATIONS, "count", "count >= 1"),
        _organization(NOTIFICATIONS),
        _belongs(NOTIFICATIONS, "user_id", "users"),
        _belongs(NOTIFICATIONS, "job_id", "jobs"),
        _belongs(NOTIFICATIONS, "interview_id", "interviews"),
        _belongs(NOTIFICATIONS, "candidate_id", "candidates"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{NOTIFICATIONS}")),
    )
    op.create_index(
        f"uq_{NOTIFICATIONS}_unread",
        NOTIFICATIONS,
        ["user_id", "kind", "group_key"],
        unique=True,
        postgresql_where=sa.text("read_at IS NULL"),
    )
    op.create_index(f"ix_{NOTIFICATIONS}_user_id", NOTIFICATIONS, ["user_id", "last_at", "id"])
    op.create_index(
        f"ix_{NOTIFICATIONS}_due",
        NOTIFICATIONS,
        ["email_due_at"],
        postgresql_where=sa.text("email_due_at IS NOT NULL"),
    )
    for column in ("job_id", "interview_id", "candidate_id"):
        op.create_index(f"ix_{NOTIFICATIONS}_{column}", NOTIFICATIONS, [column])

    op.create_table(
        SETTINGS,
        _id("user_id"),
        _id("organization_id"),
        _json("choices"),
        sa.Column("timezone", sa.Text(), nullable=True),
        sa.Column("quiet_from", sa.SmallInteger(), nullable=True),
        sa.Column("quiet_until", sa.SmallInteger(), nullable=True),
        sa.Column("daily_at", sa.SmallInteger(), server_default=sa.text("540"), nullable=False),
        _when("updated_at"),
        _check(SETTINGS, "quiet", "(quiet_from IS NULL) = (quiet_until IS NULL)"),
        _check(
            SETTINGS,
            "minutes",
            "quiet_from BETWEEN 0 AND 1439 AND quiet_until BETWEEN 0 AND 1439 "
            "AND daily_at BETWEEN 0 AND 1439",
        ),
        _organization(SETTINGS),
        _belongs(SETTINGS, "user_id", "users"),
        sa.PrimaryKeyConstraint("user_id", name=op.f(f"pk_{SETTINGS}")),
    )
    op.create_table(
        MARKS,
        _id("account_id"),
        _id("organization_id"),
        _when("seen_at"),
        _organization(MARKS),
        _belongs(MARKS, "account_id", "candidate_accounts"),
        sa.PrimaryKeyConstraint("account_id", name=op.f(f"pk_{MARKS}")),
    )
    for table in TABLES:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql(NOTIFICATIONS, ["SELECT"], role=SCHEDULER_ROLE))
    op.execute(
        f"CREATE POLICY {NOTIFICATIONS}_scheduler ON {NOTIFICATIONS} FOR SELECT "
        f"TO {SCHEDULER_ROLE} USING (true)"
    )
    op.execute(DUE_SQL)
    op.execute(f"ALTER FUNCTION {DUE} OWNER TO {SCHEDULER_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {DUE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {DUE} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {DUE}")
    for table in reversed(TABLES):
        op.drop_table(table)
