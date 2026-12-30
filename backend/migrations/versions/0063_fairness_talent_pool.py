"""Protected details kept apart; past candidates for new jobs (C9; audit Q95, Q102; ADR-0143, 0144).

- **The schema `protected_details`** holds what candidates say about themselves of their own free
  will (sex, age band, disability, caste category and the like). One table, `answers`: a one-way
  key for the person, the sealed answers, and the day. It has no candidate id, no foreign key and
  no grant: no role the services connect as can read it. They reach it only through five functions,
  which take the organisation from the transaction and never from the caller. Table and functions
  belong to `hirevion_protected`, which can't sign in.
- **`protected_details_settings`:** whether an organisation asks at all, what it asks, and who
  confirmed that legal advice was taken.
- **`future_job_consents`:** who agreed to be kept for future jobs, in which words and until when.
- **`past_candidate_contacts`:** whom a recruiter invited or added to a job from the past
  candidates, and what was written to them.
- **Applications** may now come from `past_candidates`.
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import CURRENT_ORG, grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0063"
down_revision: str | Sequence[str] | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA, OWNER = "protected_details", "hirevion_protected"
SETTINGS, CONSENTS, CONTACTS = (
    "protected_details_settings",
    "future_job_consents",
    "past_candidate_contacts",
)
SOURCE = "past_candidates"

# Whose rows: the organisation of the transaction, as every tenant table's policy reads it.
FUNCTIONS: dict[str, str] = {
    # Their own answers, given or changed: one row a person.
    "save(bytea, bytea, text, text, date, date)": """
        CREATE OR REPLACE FUNCTION protected_details.save(
            p_person bytea, p_sealed bytea, p_notice text, p_locale text, p_on date, p_until date)
        RETURNS void LANGUAGE sql SECURITY DEFINER
        SET search_path = protected_details, pg_temp AS $$
            INSERT INTO protected_details.answers
                (organization_id, person, sealed, notice_version, locale, answered_on, keep_until)
            VALUES (NULLIF(current_setting('app.org_id', true), '')::uuid, p_person,
                    p_sealed, p_notice, p_locale, p_on, p_until)
            ON CONFLICT (organization_id, person) DO UPDATE SET
                sealed = excluded.sealed, notice_version = excluded.notice_version,
                locale = excluded.locale, answered_on = excluded.answered_on,
                keep_until = excluded.keep_until
        $$""",
    # One person's, for the portal: whoever asks has to know their key.
    "own(bytea)": """
        CREATE OR REPLACE FUNCTION protected_details.own(p_person bytea)
        RETURNS TABLE (sealed bytea, notice_version text, answered_on date, keep_until date)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = protected_details, pg_temp AS $$
            SELECT a.sealed, a.notice_version, a.answered_on, a.keep_until
            FROM protected_details.answers a
            WHERE a.organization_id = NULLIF(current_setting('app.org_id', true), '')::uuid
              AND a.person = p_person
        $$""",
    "forget(bytea)": """
        CREATE OR REPLACE FUNCTION protected_details.forget(p_person bytea)
        RETURNS boolean LANGUAGE sql SECURITY DEFINER
        SET search_path = protected_details, pg_temp AS $$
            WITH gone AS (
                DELETE FROM protected_details.answers a
                WHERE a.organization_id = NULLIF(current_setting('app.org_id', true), '')::uuid
                  AND a.person = p_person RETURNING 1)
            SELECT EXISTS (SELECT 1 FROM gone)
        $$""",
    # For the group figures, still sealed.
    "for_figures(date)": """
        CREATE OR REPLACE FUNCTION protected_details.for_figures(p_today date)
        RETURNS TABLE (person bytea, sealed bytea, answered_on date)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = protected_details, pg_temp AS $$
            SELECT a.person, a.sealed, a.answered_on FROM protected_details.answers a
            WHERE a.organization_id = NULLIF(current_setting('app.org_id', true), '')::uuid
              AND a.keep_until >= p_today
        $$""",
    "expire(date)": """
        CREATE OR REPLACE FUNCTION protected_details.expire(p_today date)
        RETURNS integer LANGUAGE sql SECURITY DEFINER
        SET search_path = protected_details, pg_temp AS $$
            WITH gone AS (
                DELETE FROM protected_details.answers a
                WHERE a.organization_id = NULLIF(current_setting('app.org_id', true), '')::uuid
                  AND a.keep_until < p_today RETURNING 1)
            SELECT count(*)::integer FROM gone
        $$""",
}


def _id(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _when(name: str, *, nullable: bool = False) -> sa.Column[object]:
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), server_default=default, nullable=nullable)


def _words(name: str, default: str | None = None, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Text(), server_default=default, nullable=nullable)


def _check(table: str, name: str, rule: str) -> sa.Constraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def _to(table: str, column: str, target: str, ondelete: str | None = "CASCADE") -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{target}.organization_id", f"{target}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{target}"),
        ondelete=ondelete,
    )


def _organization(table: str) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _sources(change: str) -> None:
    """Adds or takes away `past_candidates` among an application's sources, keeping what other
    migrations put there."""
    rule = op.get_bind().scalar(
        sa.text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_applications_source' AND conrelid = 'applications'::regclass"
        )
    )
    known = [value for value in re.findall(r"'([a-z_]+)'", str(rule)) if value != SOURCE]
    wanted = [*known, SOURCE] if change == "add" else known
    op.drop_constraint(op.f("ck_applications_source"), "applications", type_="check")
    op.create_check_constraint(
        op.f("ck_applications_source"),
        "applications",
        f"source IN ({', '.join(repr(value) for value in wanted)})",
    )


def _apart() -> None:
    """The schema nobody the services connect as can read."""
    bind = op.get_bind()
    if not bind.scalar(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": OWNER}):
        op.execute(
            f"CREATE ROLE {OWNER} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB "
            "NOCREATEROLE NOREPLICATION"
        )
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    op.execute(f"REVOKE ALL ON SCHEMA {SCHEMA} FROM PUBLIC")
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.answers (
            organization_id uuid NOT NULL,
            person bytea NOT NULL CHECK (octet_length(person) = 32),
            sealed bytea NOT NULL,
            notice_version text NOT NULL,
            locale text NOT NULL,
            answered_on date NOT NULL,
            keep_until date NOT NULL,
            PRIMARY KEY (organization_id, person)
        )
        """
    )
    op.execute(f"REVOKE ALL ON {SCHEMA}.answers FROM PUBLIC")
    # The functions name the organisation; this holds if one ever forgets to.
    op.execute(f"ALTER TABLE {SCHEMA}.answers ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {SCHEMA}.answers FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS answers_tenant ON {SCHEMA}.answers")
    op.execute(
        f"CREATE POLICY answers_tenant ON {SCHEMA}.answers TO {OWNER} "
        f"USING (organization_id = {CURRENT_ORG}) WITH CHECK (organization_id = {CURRENT_ORG})"
    )
    op.execute(f"GRANT USAGE, CREATE ON SCHEMA {SCHEMA} TO {OWNER}")
    op.execute(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {APP_ROLE}")
    op.execute(f"ALTER TABLE {SCHEMA}.answers OWNER TO {OWNER}")
    for signature, body in FUNCTIONS.items():
        op.execute(body)
        op.execute(f"ALTER FUNCTION {SCHEMA}.{signature} OWNER TO {OWNER}")
        op.execute(f"REVOKE ALL ON FUNCTION {SCHEMA}.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {SCHEMA}.{signature} TO {APP_ROLE}")
    op.execute(f"REVOKE CREATE ON SCHEMA {SCHEMA} FROM {OWNER}")


def upgrade() -> None:
    _apart()
    op.create_table(
        SETTINGS,
        _id("organization_id"),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _words("country", "IN"),
        sa.Column("questions", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("least_group", sa.Integer(), server_default=sa.text("10"), nullable=False),
        sa.Column("keep_days", sa.Integer(), server_default=sa.text("730"), nullable=False),
        _id("advice_confirmed_by", nullable=True),
        _when("advice_confirmed_at", nullable=True),
        _words("advice_note", nullable=True),
        _id("updated_by", nullable=True),
        _when("created_at"),
        _when("updated_at"),
        _check(SETTINGS, "least_group", "least_group BETWEEN 5 AND 100"),
        _check(SETTINGS, "keep_days", "keep_days BETWEEN 30 AND 3650"),
        _check(SETTINGS, "advice", "NOT enabled OR advice_confirmed_at IS NOT NULL"),
        _organization(SETTINGS),
        sa.PrimaryKeyConstraint("organization_id", name=op.f(f"pk_{SETTINGS}")),
    )
    op.create_table(
        CONSENTS,
        _id("id"),
        _id("organization_id"),
        _id("candidate_id"),
        _words("channel"),
        _words("notice_version"),
        _words("wording"),
        _words("locale"),
        sa.Column("ip", postgresql.INET(), nullable=True),
        _when("given_at"),
        sa.Column("keep_until", sa.DateTime(timezone=True), nullable=False),
        _when("withdrawn_at", nullable=True),
        _check(CONSENTS, "channel", "channel IN ('portal', 'careers')"),
        _organization(CONSENTS),
        _to(CONSENTS, "candidate_id", "candidates"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CONSENTS}")),
    )
    op.create_index(
        f"uq_{CONSENTS}_standing",
        CONSENTS,
        ["organization_id", "candidate_id"],
        unique=True,
        postgresql_where=sa.text("withdrawn_at IS NULL"),
    )
    op.create_index(f"ix_{CONSENTS}_candidate_id", CONSENTS, ["candidate_id"])
    op.create_index(f"ix_{CONSENTS}_organization_id", CONSENTS, ["organization_id"])
    op.create_table(
        CONTACTS,
        _id("id"),
        _id("organization_id"),
        _id("job_id"),
        _id("candidate_id"),
        _id("application_id", nullable=True),
        _id("delivery_id", nullable=True),
        _words("action"),
        _words("status"),
        _words("subject"),
        _words("body"),
        _id("created_by"),
        _when("created_at"),
        _when("answered_at", nullable=True),
        _check(CONTACTS, "action", "action IN ('invited', 'added')"),
        _check(CONTACTS, "status", "status IN ('waiting', 'accepted', 'declined', 'added')"),
        _organization(CONTACTS),
        _to(CONTACTS, "job_id", "jobs"),
        _to(CONTACTS, "candidate_id", "candidates"),
        _to(CONTACTS, "application_id", "applications"),
        _to(CONTACTS, "delivery_id", "mail_deliveries"),
        _to(CONTACTS, "created_by", "users", None),
        sa.UniqueConstraint(
            "organization_id",
            "job_id",
            "candidate_id",
            name=op.f(f"uq_{CONTACTS}_organization_id_job_id_candidate_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CONTACTS}")),
    )
    op.create_index(f"ix_{CONTACTS}_candidate_id", CONTACTS, ["candidate_id"])
    op.create_index(f"ix_{CONTACTS}_organization_id", CONTACTS, ["organization_id"])
    op.create_index(f"ix_{CONTACTS}_application_id", CONTACTS, ["application_id"])
    for table in (SETTINGS, CONSENTS, CONTACTS):
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    _sources("add")


def downgrade() -> None:
    op.execute(f"UPDATE applications SET source = 'upload' WHERE source = '{SOURCE}'")  # noqa: S608  # nosec B608
    _sources("remove")
    op.drop_table(CONTACTS)
    op.drop_table(CONSENTS)
    op.drop_table(SETTINGS)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
