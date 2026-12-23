"""Outgoing webhooks (Q164; ADR-0127).

- **`webhook_endpoints`:** the addresses an organisation's own systems listen on, the events each
  wants, and its signing secret, sealed.
- **`webhook_deliveries`:** one event for one address: what is sent, when it is tried next and what
  the last answer was. It is written in the transaction of the change it tells about.
- **`scheduler_due_webhooks`:** the deliveries whose time has come, in every organisation, a few
  per address so that a slow one doesn't hold up the others. It belongs to `hirevion_scheduler`
  and gives back ids only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0054"
down_revision: str | Sequence[str] | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENDPOINTS, DELIVERIES = "webhook_endpoints", "webhook_deliveries"
TABLES = (ENDPOINTS, DELIVERIES)

DUE = "scheduler_due_webhooks(timestamptz, integer, integer)"
DUE_SQL = """
CREATE FUNCTION scheduler_due_webhooks(p_now timestamptz, p_limit integer, p_each integer)
RETURNS TABLE (organization_id uuid, delivery_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT due.organization_id, due.id
    FROM webhook_endpoints e
    JOIN organizations o ON o.id = e.organization_id AND o.status = 'active'
    CROSS JOIN LATERAL (
        SELECT d.organization_id, d.id, d.next_attempt_at
        FROM webhook_deliveries d
        WHERE d.endpoint_id = e.id AND d.status = 'waiting' AND d.next_attempt_at <= p_now
        ORDER BY d.next_attempt_at, d.id
        LIMIT least(greatest(p_each, 0), 100)
    ) due
    WHERE e.enabled
    ORDER BY due.next_attempt_at, due.id
    LIMIT least(greatest(p_limit, 0), 1000)
$$
"""


def _id(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=False)


def _when(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _maybe(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _words(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Text(), nullable=nullable)


def _check(table: str, name: str, rule: str) -> sa.Constraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def _organization(table: str) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def upgrade() -> None:
    op.create_table(
        ENDPOINTS,
        _id("id"),
        _id("organization_id"),
        _words("name"),
        _words("url"),
        sa.Column("events", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("sealed_secrets", sa.LargeBinary(), nullable=True),
        _maybe("previous_secret_until"),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _maybe("failing_since"),
        _maybe("last_success_at"),
        _maybe("stopped_at"),
        _words("stopped_because", nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _when("created_at"),
        _check(ENDPOINTS, "name", "length(name) BETWEEN 1 AND 80"),
        _check(ENDPOINTS, "url", "length(url) BETWEEN 1 AND 2000"),
        _check(ENDPOINTS, "events", "cardinality(events) >= 1"),
        _check(ENDPOINTS, "stopped_because", "stopped_because IN ('gone', 'failing')"),
        _organization(ENDPOINTS),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f(f"uq_{ENDPOINTS}_organization_id_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ENDPOINTS}")),
    )
    op.create_table(
        DELIVERIES,
        _id("id"),
        _id("organization_id"),
        _id("endpoint_id"),
        _id("event_id"),
        _words("event"),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'waiting'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _when("next_attempt_at"),
        _maybe("last_attempt_at"),
        sa.Column("response_status", sa.Integer(), nullable=True),
        _words("problem", nullable=True),
        sa.Column("took_ms", sa.Integer(), nullable=True),
        sa.Column("sent_again_by", sa.Uuid(), nullable=True),
        _when("created_at"),
        _check(DELIVERIES, "status", "status IN ('waiting', 'delivered', 'failed')"),
        _check(DELIVERIES, "attempts", "attempts >= 0"),
        _organization(DELIVERIES),
        sa.ForeignKeyConstraint(
            ["organization_id", "endpoint_id"],
            [f"{ENDPOINTS}.organization_id", f"{ENDPOINTS}.id"],
            name=op.f(f"fk_{DELIVERIES}_organization_id_endpoint_id_{ENDPOINTS}"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{DELIVERIES}")),
    )
    op.create_index(f"ix_{DELIVERIES}_endpoint", DELIVERIES, ["endpoint_id", "created_at", "id"])
    op.create_index(
        f"ix_{DELIVERIES}_due",
        DELIVERIES,
        ["endpoint_id", "next_attempt_at"],
        postgresql_where=sa.text("status = 'waiting'"),
    )
    for table in TABLES:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
        op.execute(grant_sql(table, ["SELECT"], role=SCHEDULER_ROLE))
        op.execute(
            f"CREATE POLICY {table}_scheduler ON {table} FOR SELECT TO {SCHEDULER_ROLE} "
            "USING (true)"
        )
    op.execute(DUE_SQL)
    op.execute(f"ALTER FUNCTION {DUE} OWNER TO {SCHEDULER_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {DUE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {DUE} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {DUE}")
    for table in reversed(TABLES):
        op.drop_table(table)
