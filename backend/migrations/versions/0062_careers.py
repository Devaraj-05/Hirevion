"""Careers pages and applications (Q104; ADR-0151).

- **`careers_pages`:** an organisation's page: its address, whether it is open, and what it says.
- **`job_postings`:** which jobs are shown there, until when, and the job's own questions.
- **`careers_applications`:** what a person sent with the form. It counts only once they confirm
  their email address; until then it is `waiting`, belongs to nobody and expires.
- **`applications.source`** gains `careers`.
- **Three look-ups before the organisation is known:** the page's address, a confirmation link,
  and the applications nobody confirmed. All belong to `hirevion_scheduler` and give back ids only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import CITEXT, JSONB

from hirevion_core.db.rls import grant_sql, tenant_policy_sql
from hirevion_core.settings import APP_ROLE, SCHEDULER_ROLE

revision: str = "0062"
down_revision: str | Sequence[str] | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAGES, POSTINGS, APPLICATIONS = "careers_pages", "job_postings", "careers_applications"
TABLES = (PAGES, POSTINGS, APPLICATIONS)
SOURCES = ("upload", "ats")

FUNCTIONS = {
    "careers_page_organization(text)": """
CREATE FUNCTION careers_page_organization(p_slug text)
RETURNS TABLE (organization_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT p.organization_id
    FROM careers_pages p
    JOIN organizations o ON o.id = p.organization_id AND o.status = 'active'
    WHERE p.slug = p_slug::citext AND p.enabled
$$
""",
    "careers_application_by_token(bytea)": """
CREATE FUNCTION careers_application_by_token(p_hash bytea)
RETURNS TABLE (organization_id uuid, careers_application_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT a.organization_id, a.id
    FROM careers_applications a
    JOIN organizations o ON o.id = a.organization_id AND o.status = 'active'
    WHERE a.token_hash = p_hash
$$
""",
    "scheduler_expired_careers_applications(timestamptz, integer)": """
CREATE FUNCTION scheduler_expired_careers_applications(p_now timestamptz, p_limit integer)
RETURNS TABLE (organization_id uuid, careers_application_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT a.organization_id, a.id
    FROM careers_applications a
    WHERE a.status = 'waiting' AND a.expires_at <= p_now
    ORDER BY a.expires_at
    LIMIT least(greatest(p_limit, 0), 1000)
$$
""",
}


def _when(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _maybe(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _words(name: str, *, default: str | None = None, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Text(), server_default=default, nullable=nullable)


def _switch(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Boolean(), server_default=sa.false(), nullable=False)


def _json(name: str, empty: str) -> sa.Column[object]:
    # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
    return sa.Column(name, JSONB(), server_default=sa.text(f"'{empty}'::jsonb"), nullable=False)


def _belongs(table: str, column: str, to: str, *, cascade: bool = False) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{to}.organization_id", f"{to}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{to}"),
        ondelete="CASCADE" if cascade else None,
    )


def _organization(table: str) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _check(table: str, name: str, rule: str) -> sa.Constraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    op.create_table(
        PAGES,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        _when("created_at"),
        _when("updated_at"),
        sa.Column("slug", CITEXT(), nullable=False),
        _switch("enabled"),
        _words("intro", default=""),
        _words("privacy_url", nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        _check(PAGES, "slug", "slug::text ~ '^[a-z0-9]([a-z0-9-]{1,58}[a-z0-9])$'"),
        _belongs(PAGES, "updated_by", "users"),
        _organization(PAGES),
        sa.UniqueConstraint("slug", name=op.f(f"uq_{PAGES}_slug")),
        sa.PrimaryKeyConstraint("organization_id", name=op.f(f"pk_{PAGES}")),
    )
    op.create_table(
        POSTINGS,
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        _when("created_at"),
        _when("updated_at"),
        _switch("published"),
        _maybe("published_at"),
        sa.Column("closes_on", sa.Date(), nullable=True),
        _switch("show_salary"),
        _json("questions", "[]"),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        _check(POSTINGS, "published", "NOT published OR published_at IS NOT NULL"),
        _belongs(POSTINGS, "job_id", "jobs", cascade=True),
        _belongs(POSTINGS, "updated_by", "users"),
        _organization(POSTINGS),
        sa.PrimaryKeyConstraint("job_id", name=op.f(f"pk_{POSTINGS}")),
    )
    op.create_table(
        APPLICATIONS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        _when("created_at"),
        _when("updated_at"),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        _words("status", default="waiting"),
        _words("name"),
        sa.Column("email", CITEXT(), nullable=False),
        _words("phone", nullable=True),
        _words("locale"),
        _json("answers", "[]"),
        _words("filename", nullable=True),
        _words("content_type"),
        sa.Column("size", sa.BigInteger(), nullable=False),
        _words("sha256"),
        _words("blob_path"),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _maybe("confirmed_at"),
        sa.Column("delivery_id", sa.Uuid(), nullable=True),
        _switch("future_jobs"),
        _json("consent", "{}"),
        _words("ip", nullable=True),
        _words("user_agent", nullable=True),
        _check(APPLICATIONS, "status", "status IN ('waiting', 'confirmed', 'repeated')"),
        _check(
            APPLICATIONS,
            "confirmed",
            "(status = 'waiting') = (confirmed_at IS NULL) "
            "AND (status = 'waiting') = (candidate_id IS NULL) "
            "AND (status = 'waiting') = (application_id IS NULL)",
        ),
        _belongs(APPLICATIONS, "job_id", "jobs", cascade=True),
        _belongs(APPLICATIONS, "candidate_id", "candidates", cascade=True),
        _belongs(APPLICATIONS, "application_id", "applications", cascade=True),
        _organization(APPLICATIONS),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f(f"uq_{APPLICATIONS}_organization_id_id")
        ),
        sa.UniqueConstraint("token_hash", name=op.f(f"uq_{APPLICATIONS}_token_hash")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{APPLICATIONS}")),
    )
    op.create_index(f"ix_{APPLICATIONS}_job_id", APPLICATIONS, ["job_id"])
    op.create_index(
        f"ix_{APPLICATIONS}_application_id", APPLICATIONS, ["application_id", "created_at"]
    )
    op.create_index(f"ix_{APPLICATIONS}_candidate_id", APPLICATIONS, ["candidate_id"])
    op.create_index(
        f"ix_{APPLICATIONS}_expires_at",
        APPLICATIONS,
        ["expires_at"],
        postgresql_where=sa.text("status = 'waiting'"),
    )
    for table in TABLES:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    # What the look-ups read. A posting is always read inside its own organisation.
    for table in (PAGES, APPLICATIONS):
        op.execute(grant_sql(table, ["SELECT"], role=SCHEDULER_ROLE))
        op.execute(
            f"CREATE POLICY {table}_scheduler ON {table} FOR SELECT TO {SCHEDULER_ROLE} "
            "USING (true)"
        )
    for signature, sql in FUNCTIONS.items():
        op.execute(sql)
        op.execute(f"ALTER FUNCTION {signature} OWNER TO {SCHEDULER_ROLE}")
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {APP_ROLE}")
    _sources((*SOURCES, "careers"))


def _sources(sources: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_applications_source"), "applications", type_="check")
    op.create_check_constraint(
        op.f("ck_applications_source"),
        "applications",
        f"source IN ({', '.join(repr(source) for source in sources)})",
    )


def downgrade() -> None:
    op.execute("UPDATE applications SET source = 'upload' WHERE source = 'careers'")
    _sources(SOURCES)
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    for table in reversed(TABLES):
        op.drop_table(table)
