"""Text and WhatsApp messages (C9, Q113; ADR-0153).

- **`text_settings`:** an organisation's providers, senders and approved templates. The keys are
  sealed under `HV_INTEGRATIONS_KEY`. Without a row, or turned off, nothing is ever sent.
- **`text_consents`:** for each candidate and channel, the number they proved to be theirs, what
  they agreed to and when, and when they stopped it.
- **`text_messages`:** what was sent and what became of it. It is its own queue.
- **`scheduler_due_texts`:** what is due in every organisation. It belongs to
  `hirevion_scheduler` and gives back ids only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0065"
down_revision: str | Sequence[str] | None = "0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SETTINGS, CONSENTS, MESSAGES = "text_settings", "text_consents", "text_messages"
TABLES = (SETTINGS, CONSENTS, MESSAGES)
CHANNEL = "channel IN ('sms', 'whatsapp')"

DUE = "scheduler_due_texts(timestamptz, integer)"
DUE_SQL = """
CREATE FUNCTION scheduler_due_texts(p_now timestamptz, p_limit integer)
RETURNS TABLE (organization_id uuid, message_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT t.organization_id, t.id
    FROM text_messages t
    JOIN organizations o ON o.id = t.organization_id AND o.status = 'active'
    WHERE t.status IN ('waiting', 'sending') AND t.due_at <= p_now
    ORDER BY t.due_at
    LIMIT least(greatest(p_limit, 0), 1000)
$$
"""


def _id(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _text(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Text(), nullable=nullable)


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
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{other}.organization_id", f"{other}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{other}"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        SETTINGS,
        _id("organization_id"),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _text("sms_provider", nullable=True),
        _text("whatsapp_provider", nullable=True),
        _json("config"),
        _json("templates"),
        sa.Column("sealed", sa.LargeBinary(), nullable=True),
        sa.Column("per_day", sa.Integer(), server_default=sa.text("500"), nullable=False),
        _id("updated_by", nullable=True),
        _when("updated_at"),
        _check(SETTINGS, "sms_provider", "sms_provider IN ('twilio', 'msg91')"),
        _check(SETTINGS, "whatsapp_provider", "whatsapp_provider IN ('twilio', 'meta')"),
        _check(SETTINGS, "per_day", "per_day >= 0"),
        _organization(SETTINGS),
        sa.PrimaryKeyConstraint("organization_id", name=op.f(f"pk_{SETTINGS}")),
    )
    op.create_table(
        CONSENTS,
        _id("id"),
        _id("organization_id"),
        _id("candidate_id"),
        _text("channel"),
        _text("number", nullable=True),
        _maybe("agreed_at"),
        _text("wording", nullable=True),
        _text("locale", nullable=True),
        _maybe("stopped_at"),
        _text("stopped_by", nullable=True),
        _text("pending_number", nullable=True),
        _text("pending_wording", nullable=True),
        _text("code_hash", nullable=True),
        _maybe("code_expires_at"),
        sa.Column("code_attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        _maybe("last_heard_at"),
        _when("created_at"),
        _check(CONSENTS, "channel", CHANNEL),
        _check(CONSENTS, "agreed", "agreed_at IS NULL OR (number IS NOT NULL AND wording <> '')"),
        _check(CONSENTS, "stopped_by", "stopped_by IN ('portal', 'reply', 'provider')"),
        _organization(CONSENTS),
        _belongs(CONSENTS, "candidate_id", "candidates"),
        sa.UniqueConstraint(
            "candidate_id", "channel", name=op.f(f"uq_{CONSENTS}_candidate_id_channel")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CONSENTS}")),
    )
    op.create_index(f"ix_{CONSENTS}_number", CONSENTS, ["organization_id", "number"])
    op.create_table(
        MESSAGES,
        _id("id"),
        _id("organization_id"),
        _id("candidate_id"),
        _id("application_id", nullable=True),
        _id("interview_id", nullable=True),
        _text("purpose"),
        _text("channel"),
        _text("number"),
        _text("body"),
        _json("fields"),
        sa.Column("sealed", sa.LargeBinary(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'waiting'"), nullable=False),
        _text("reason", nullable=True),
        _text("detail", nullable=True),
        _text("provider"),
        _text("provider_id", nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("segments", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("cost", sa.Numeric(12, 6), nullable=True),
        _text("currency", nullable=True),
        _when("due_at"),
        _maybe("useless_after"),
        _maybe("sent_at"),
        _maybe("settled_at"),
        _when("created_at"),
        _check(MESSAGES, "channel", CHANNEL),
        _check(
            MESSAGES,
            "status",
            "status IN ('waiting', 'sending', 'sent', 'delivered', 'read', 'failed', 'skipped')",
        ),
        _organization(MESSAGES),
        _belongs(MESSAGES, "candidate_id", "candidates"),
        _belongs(MESSAGES, "application_id", "applications"),
        _belongs(MESSAGES, "interview_id", "interviews"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{MESSAGES}")),
    )
    op.create_index(
        f"ix_{MESSAGES}_due",
        MESSAGES,
        ["due_at"],
        postgresql_where=sa.text("status IN ('waiting', 'sending')"),
    )
    op.create_index(
        f"uq_{MESSAGES}_provider_id",
        MESSAGES,
        ["organization_id", "provider", "provider_id"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NOT NULL"),
    )
    op.create_index(
        f"ix_{MESSAGES}_organization_id_created", MESSAGES, ["organization_id", "created_at"]
    )
    for column in ("candidate_id", "application_id", "interview_id"):
        op.create_index(f"ix_{MESSAGES}_{column}", MESSAGES, [column])
    for table in TABLES:
        if table != SETTINGS:
            op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql(MESSAGES, ["SELECT"], role=SCHEDULER_ROLE))
    op.execute(
        f"CREATE POLICY {MESSAGES}_scheduler ON {MESSAGES} FOR SELECT "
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
