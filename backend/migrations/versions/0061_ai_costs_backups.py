"""Costs of every AI call and interview; backup and alert records (C9).

- `ai_invocations` says where a call's price comes from and which price list was used; a call
  whose price nobody knows keeps what it counts for in a budget (audit Q159; ADR-0138).
- `ai_budget_notices`: which of its budget's warnings an organisation was already sent.
- `interview_costs`: what each interview cost, kept when its recordings are gone (Q161).
- `backup_runs`: each backup and each tested restore (Q156; ADR-0139). It belongs to no
  organisation; the app reads only the summary, `operations_health()`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0061"
down_revision: str | Sequence[str] | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INTERVIEW = "(COALESCE(input_refs ->> 'interview_id', input_refs ->> 'interview'))"
FUNCTION = "operations_health()"
# The backup's own times: how old the newest good one is, when the last restore was tested and
# whether it worked. Without any backup, the data has been unprotected since the platform began.
OPERATIONS_SQL = """
CREATE FUNCTION operations_health()
RETURNS TABLE (
    unpriced_calls_day bigint,
    unpriced_models text[],
    backup_at timestamptz,
    backup_seconds double precision,
    backup_failed_at timestamptz,
    restore_test_at timestamptz,
    restore_test_seconds double precision,
    restore_test_failed_at timestamptz,
    protected_since timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT
        (SELECT count(*) FROM ai_invocations
           WHERE occurred_at >= now() - interval '1 day' AND cost_basis = 'unpriced'),
        (SELECT coalesce(array_agg(DISTINCT model ORDER BY model), '{}') FROM ai_invocations
           WHERE occurred_at >= now() - interval '1 day' AND cost_basis = 'unpriced'),
        (SELECT max(started_at) FROM backup_runs WHERE kind = 'backup' AND status = 'ok'),
        (SELECT seconds FROM backup_runs WHERE kind = 'backup' AND status = 'ok'
           ORDER BY started_at DESC LIMIT 1),
        (SELECT max(finished_at) FROM backup_runs WHERE kind = 'backup' AND status = 'failed'),
        (SELECT max(finished_at) FROM backup_runs WHERE kind = 'restore_test' AND status = 'ok'),
        (SELECT seconds FROM backup_runs WHERE kind = 'restore_test' AND status = 'ok'
           ORDER BY finished_at DESC LIMIT 1),
        (SELECT max(finished_at) FROM backup_runs
           WHERE kind = 'restore_test' AND status = 'failed'),
        (SELECT min(created_at) FROM organizations)
$$
"""


def upgrade() -> None:
    op.add_column("ai_invocations", sa.Column("cost_basis", sa.Text(), nullable=True))
    op.add_column("ai_invocations", sa.Column("price_version", sa.Text(), nullable=True))
    op.add_column("ai_invocations", sa.Column("assumed_usd", sa.Numeric(), nullable=True))
    op.create_check_constraint(
        op.f("ck_ai_invocations_cost_basis"),
        "ai_invocations",
        "cost_basis IN ('list', 'estimate', 'set', 'unpriced')",
    )
    op.create_index(
        "ix_ai_invocations_interview",
        "ai_invocations",
        ["organization_id", sa.text(INTERVIEW)],
        postgresql_where=sa.text("input_refs ?| ARRAY['interview_id', 'interview']"),
    )

    op.create_table(
        "ai_budget_notices",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("percent", sa.Integer(), nullable=False),
        sa.Column("budget_usd", sa.Numeric(), nullable=False),
        sa.Column("spent_usd", sa.Numeric(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("percent BETWEEN 1 AND 100", name=op.f("ck_ai_budget_notices_percent")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_ai_budget_notices_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint(
            "organization_id", "month", "percent", "budget_usd", name=op.f("pk_ai_budget_notices")
        ),
    )
    for statement in tenant_policy_sql("ai_budget_notices"):
        op.execute(statement)
    op.execute(grant_sql("ai_budget_notices", ["SELECT", "INSERT"]))

    op.create_table(
        "interview_costs",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price_version", sa.Text(), nullable=False),
        sa.Column("usd", sa.Numeric(), nullable=False),
        sa.Column("estimated_usd", sa.Numeric(), nullable=False),
        sa.Column("unpriced_calls", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("lines", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "stored_bytes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_interview_costs_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            name=op.f("fk_interview_costs_organization_id_interviews"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("interview_id", name=op.f("pk_interview_costs")),
    )
    op.create_index(
        op.f("ix_interview_costs_organization_id"), "interview_costs", ["organization_id"]
    )
    for statement in tenant_policy_sql("interview_costs"):
        op.execute(statement)
    op.execute(grant_sql("interview_costs", ["SELECT", "INSERT", "UPDATE", "DELETE"]))

    op.create_table(
        "backup_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("backup", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seconds", sa.Double(), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('backup', 'restore_test')", name=op.f("ck_backup_runs_kind")),
        sa.CheckConstraint("status IN ('ok', 'failed')", name=op.f("ck_backup_runs_status")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backup_runs")),
    )
    op.create_index("ix_backup_runs_kind_started_at", "backup_runs", ["kind", "started_at"])
    op.execute(grant_sql("backup_runs", ["SELECT"], role=SCHEDULER_ROLE))
    op.execute(grant_sql("ai_invocations", ["SELECT"], role=SCHEDULER_ROLE))
    op.execute(
        f"CREATE POLICY ai_invocations_scheduler ON ai_invocations FOR SELECT TO {SCHEDULER_ROLE} "
        "USING (true)"
    )
    op.execute(OPERATIONS_SQL)
    op.execute(f"ALTER FUNCTION {FUNCTION} OWNER TO {SCHEDULER_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP POLICY ai_invocations_scheduler ON ai_invocations")
    # (the role and table names are constants of the migration)
    op.execute(f"REVOKE SELECT ON ai_invocations FROM {SCHEDULER_ROLE}")  # noqa: S608  # nosec B608
    op.drop_table("backup_runs")
    op.drop_table("interview_costs")
    op.drop_table("ai_budget_notices")
    op.drop_index("ix_ai_invocations_interview", table_name="ai_invocations")
    op.drop_constraint(op.f("ck_ai_invocations_cost_basis"), "ai_invocations", type_="check")
    op.drop_column("ai_invocations", "assumed_usd")
    op.drop_column("ai_invocations", "price_version")
    op.drop_column("ai_invocations", "cost_basis")
