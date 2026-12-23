"""Emails to candidates, and what became of every email (Q40, Q42, Q44, Q112; ADR-0121).

- **`mail_deliveries`:** one row for each queued email, with its state: waiting, sent, delivered,
  bounced, failed, skipped. An invitation and a message point at theirs.
- **`mail_blocks`:** addresses that get no more email, and why.
- **`message_templates`, `message_template_versions`:** the organisation's own texts.
- **`message_batches`, `candidate_messages`:** what a person sent, and the private email to each
  candidate in it.
- **`scheduler_due_messages`:** the messages whose time has come, in every organisation.
- **`mail_delivery_by_provider_id`:** a mail provider names an email by its own id, before the
  organisation is known. Both functions belong to `hirevion_scheduler` and give back ids only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0052"
down_revision: str | Sequence[str] | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DELIVERIES, BLOCKS = "mail_deliveries", "mail_blocks"
TEMPLATES, VERSIONS = "message_templates", "message_template_versions"
BATCHES, MESSAGES = "message_batches", "candidate_messages"
TABLES = (DELIVERIES, BLOCKS, TEMPLATES, VERSIONS, BATCHES, MESSAGES)
PURPOSES = ("general", "shortlisted", "selected", "rejected")
STATES = ("waiting", "sent", "delivered", "bounced", "failed", "skipped")
MESSAGE_STATES = ("scheduled", "queued", "skipped", "cancelled")
REASONS = ("bounced", "complaint", "unsubscribed")

DUE = "scheduler_due_messages(timestamptz, integer)"
DUE_SQL = """
CREATE FUNCTION scheduler_due_messages(p_now timestamptz, p_limit integer)
RETURNS TABLE (organization_id uuid, message_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT m.organization_id, m.id
    FROM candidate_messages m
    JOIN organizations o ON o.id = m.organization_id AND o.status = 'active'
    WHERE m.status = 'scheduled' AND m.send_at <= p_now
    ORDER BY m.send_at
    LIMIT least(greatest(p_limit, 0), 1000)
$$
"""
FIND = "mail_delivery_by_provider_id(text)"
FIND_SQL = """
CREATE FUNCTION mail_delivery_by_provider_id(p_id text)
RETURNS TABLE (organization_id uuid, delivery_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT d.organization_id, d.id FROM mail_deliveries d WHERE d.provider_id = p_id LIMIT 1
$$
"""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _id() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
    ]


def _when(name: str, now: str = "now()") -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text(now), nullable=False)


def _maybe(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _text(name: str, *, default: str | None = None, null: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Text(), server_default=default, nullable=null)


def _ref(name: str, *, null: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=null)


def _keys(table: str) -> list[sa.Constraint]:
    return [
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def _belongs(table: str, column: str, to: str, *, cascade: bool = False) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{to}.organization_id", f"{to}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{to}"),
        ondelete="CASCADE" if cascade else None,
    )


def _check(table: str, name: str, rule: str) -> sa.Constraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def _unique(table: str, *columns: str) -> sa.Constraint:
    return sa.UniqueConstraint(*columns, name=op.f(f"uq_{table}_{'_'.join(columns)}"))


def upgrade() -> None:
    op.create_table(
        DELIVERIES,
        *_id(),
        _ref("candidate_id", null=True),
        _text("template"),
        sa.Column("address", postgresql.CITEXT(), nullable=False),
        _text("status", default="waiting"),
        sa.Column("permanent", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _text("detail", null=True),
        _text("provider_id", null=True),
        _when("created_at"),
        _maybe("sent_at"),
        _maybe("settled_at"),
        _check(DELIVERIES, "status", _in("status", STATES)),
        _belongs(DELIVERIES, "candidate_id", "candidates", cascade=True),
        _unique(DELIVERIES, "organization_id", "id"),
        *_keys(DELIVERIES),
    )
    op.create_index(f"ix_{DELIVERIES}_candidate_id", DELIVERIES, ["candidate_id", "created_at"])
    op.create_index(
        f"ix_{DELIVERIES}_provider_id",
        DELIVERIES,
        ["provider_id"],
        postgresql_where=sa.text("provider_id IS NOT NULL"),
    )
    op.create_index(
        f"ix_{DELIVERIES}_created_at",
        DELIVERIES,
        ["created_at"],
        postgresql_where=sa.text("candidate_id IS NULL"),
    )
    op.create_table(
        BLOCKS,
        *_id(),
        sa.Column("address", postgresql.CITEXT(), nullable=False),
        _text("reason"),
        _ref("candidate_id", null=True),
        _text("detail", null=True),
        _when("created_at"),
        _check(BLOCKS, "reason", _in("reason", REASONS)),
        _belongs(BLOCKS, "candidate_id", "candidates", cascade=True),
        _unique(BLOCKS, "organization_id", "address", "reason"),
        *_keys(BLOCKS),
    )
    op.create_index(f"ix_{BLOCKS}_candidate_id", BLOCKS, ["candidate_id"])
    op.create_table(
        TEMPLATES,
        *_id(),
        _when("created_at"),
        _when("updated_at"),
        _text("purpose"),
        _text("name"),
        _text("subject"),
        _text("body"),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _ref("updated_by"),
        _maybe("archived_at"),
        _check(TEMPLATES, "purpose", _in("purpose", PURPOSES)),
        _belongs(TEMPLATES, "updated_by", "users"),
        _unique(TEMPLATES, "organization_id", "id"),
        *_keys(TEMPLATES),
    )
    op.create_index(
        f"uq_{TEMPLATES}_name",
        TEMPLATES,
        ["organization_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        VERSIONS,
        *_id(),
        _ref("template_id"),
        sa.Column("version", sa.Integer(), nullable=False),
        _text("name"),
        _text("subject"),
        _text("body"),
        _ref("created_by"),
        _when("created_at"),
        _belongs(VERSIONS, "template_id", TEMPLATES, cascade=True),
        _belongs(VERSIONS, "created_by", "users"),
        _unique(VERSIONS, "template_id", "version"),
        *_keys(VERSIONS),
    )
    op.create_table(
        BATCHES,
        *_id(),
        _ref("job_id", null=True),
        _text("purpose"),
        _ref("template_id", null=True),
        sa.Column("template_version", sa.Integer(), nullable=True),
        _text("subject"),
        _text("body"),
        _maybe("send_at"),
        _ref("created_by"),
        _when("created_at"),
        _check(BATCHES, "purpose", _in("purpose", PURPOSES)),
        _belongs(BATCHES, "job_id", "jobs", cascade=True),
        _belongs(BATCHES, "template_id", TEMPLATES),
        _belongs(BATCHES, "created_by", "users"),
        _unique(BATCHES, "organization_id", "id"),
        *_keys(BATCHES),
    )
    op.create_index(f"ix_{BATCHES}_job_id", BATCHES, ["job_id", "created_at"])
    op.create_table(
        MESSAGES,
        *_id(),
        _ref("batch_id"),
        _ref("candidate_id"),
        _ref("application_id"),
        _text("status"),
        _text("reason", null=True),
        _text("subject", default=""),
        _text("body", default=""),
        _maybe("send_at"),
        _ref("delivery_id", null=True),
        _ref("cancelled_by", null=True),
        # As the hiring status history: a decision and its email are made in one transaction, and
        # which came first is what says whether the person has been told of it.
        _when("created_at", "clock_timestamp()"),
        _check(MESSAGES, "status", _in("status", MESSAGE_STATES)),
        _check(MESSAGES, "queued", "(status = 'queued') = (delivery_id IS NOT NULL)"),
        _check(MESSAGES, "scheduled", "status <> 'scheduled' OR send_at IS NOT NULL"),
        _belongs(MESSAGES, "batch_id", BATCHES, cascade=True),
        _belongs(MESSAGES, "candidate_id", "candidates", cascade=True),
        _belongs(MESSAGES, "application_id", "applications", cascade=True),
        _belongs(MESSAGES, "delivery_id", DELIVERIES),
        _belongs(MESSAGES, "cancelled_by", "users"),
        _unique(MESSAGES, "batch_id", "application_id"),
        *_keys(MESSAGES),
    )
    op.create_index(f"ix_{MESSAGES}_application_id", MESSAGES, ["application_id", "created_at"])
    op.create_index(f"ix_{MESSAGES}_candidate_id", MESSAGES, ["candidate_id"])
    op.create_index(f"ix_{MESSAGES}_delivery_id", MESSAGES, ["delivery_id"])
    op.create_index(
        f"ix_{MESSAGES}_due",
        MESSAGES,
        ["send_at"],
        postgresql_where=sa.text("status = 'scheduled'"),
    )
    op.add_column("invitations", _ref("delivery_id", null=True))
    op.create_foreign_key(
        op.f(f"fk_invitations_organization_id_delivery_id_{DELIVERIES}"),
        "invitations",
        DELIVERIES,
        ["organization_id", "delivery_id"],
        ["organization_id", "id"],
    )
    op.create_index("ix_invitations_delivery_id", "invitations", ["delivery_id"])
    for table in TABLES:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    for table in (DELIVERIES, MESSAGES):
        op.execute(grant_sql(table, ["SELECT"], role=SCHEDULER_ROLE))
        op.execute(
            f"CREATE POLICY {table}_scheduler ON {table} FOR SELECT TO {SCHEDULER_ROLE} "
            "USING (true)"
        )
    for function, sql in ((DUE, DUE_SQL), (FIND, FIND_SQL)):
        op.execute(sql)
        op.execute(f"ALTER FUNCTION {function} OWNER TO {SCHEDULER_ROLE}")
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {DUE}")
    op.execute(f"DROP FUNCTION {FIND}")
    op.drop_column("invitations", "delivery_id")
    for table in reversed(TABLES):
        op.drop_table(table)
