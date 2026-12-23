"""Candidates choose their own time (Q109; ADR-0122), and calendar files (Q40).

- **`booking_pages`:** the times a recruiter offers for a job, and the rules for taking one.
- **`booking_slots`:** each time. **`bookings`:** who took which place of it; a place can be taken
  once, whatever happens at the same moment.
- **`interviews`:** the page a candidate chooses from, when they chose, whether they said that no
  time suits them, and how often what their calendar shows has changed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0053"
down_revision: str | Sequence[str] | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAGES, SLOTS, BOOKINGS = "booking_pages", "booking_slots", "bookings"
TABLES = (PAGES, SLOTS, BOOKINGS)
KINDS = ("invitation", "reminder", "reschedule", "cancellation")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ref(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=False)


def _when(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _maybe(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _count(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Integer(), nullable=False)


def _organization(table: str) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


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
        PAGES,
        _ref("id"),
        _ref("organization_id"),
        _when("created_at"),
        _when("updated_at"),
        _ref("job_id"),
        _ref("created_by"),
        sa.Column("timezone", sa.Text(), nullable=False),
        _count("slot_minutes"),
        _count("per_time"),
        _count("notice_minutes"),
        _count("change_minutes"),
        _maybe("book_by"),
        _maybe("closed_at"),
        _check(PAGES, "slot_minutes", "slot_minutes BETWEEN 15 AND 1440"),
        _check(PAGES, "per_time", "per_time BETWEEN 1 AND 200"),
        _check(PAGES, "notice_minutes", "notice_minutes BETWEEN 0 AND 20160"),
        _check(PAGES, "change_minutes", "change_minutes BETWEEN 0 AND 20160"),
        _belongs(PAGES, "job_id", "jobs", cascade=True),
        _belongs(PAGES, "created_by", "users"),
        _organization(PAGES),
        _unique(PAGES, "organization_id", "id"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PAGES}")),
    )
    op.create_index(f"ix_{PAGES}_job_id", PAGES, ["job_id", "created_at"])
    op.create_table(
        SLOTS,
        _ref("id"),
        _ref("organization_id"),
        _ref("page_id"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        _check(SLOTS, "order", "starts_at < ends_at"),
        _belongs(SLOTS, "page_id", PAGES, cascade=True),
        _organization(SLOTS),
        _unique(SLOTS, "organization_id", "id"),
        _unique(SLOTS, "page_id", "starts_at"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{SLOTS}")),
    )
    op.create_table(
        BOOKINGS,
        _ref("organization_id"),
        _ref("interview_id"),
        _ref("slot_id"),
        _count("seat"),
        _when("created_at"),
        _check(BOOKINGS, "seat", "seat >= 1"),
        _belongs(BOOKINGS, "interview_id", "interviews", cascade=True),
        _belongs(BOOKINGS, "slot_id", SLOTS),
        _organization(BOOKINGS),
        _unique(BOOKINGS, "slot_id", "seat"),
        sa.PrimaryKeyConstraint("interview_id", name=op.f(f"pk_{BOOKINGS}")),
    )
    for table in TABLES:
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.add_column("interviews", sa.Column("booking_page_id", sa.Uuid(), nullable=True))
    op.add_column("interviews", _maybe("booked_at"))
    op.add_column("interviews", _maybe("no_time_at"))
    op.add_column("interviews", sa.Column("no_time_note", sa.Text(), nullable=True))
    op.add_column(
        "interviews",
        sa.Column("calendar_sequence", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_foreign_key(
        op.f(f"fk_interviews_organization_id_booking_page_id_{PAGES}"),
        "interviews",
        PAGES,
        ["organization_id", "booking_page_id"],
        ["organization_id", "id"],
    )
    op.create_index(
        "ix_interviews_booking_page_id",
        "interviews",
        ["booking_page_id"],
        postgresql_where=sa.text("booking_page_id IS NOT NULL"),
    )
    _kinds((*KINDS, "booking"))


def _kinds(kinds: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_invitations_kind"), "invitations", type_="check")
    op.create_check_constraint(op.f("ck_invitations_kind"), "invitations", _in("kind", kinds))


def downgrade() -> None:
    op.execute("DELETE FROM invitations WHERE kind = 'booking'")
    _kinds(KINDS)
    for column in ("calendar_sequence", "no_time_note", "no_time_at", "booked_at"):
        op.drop_column("interviews", column)
    op.drop_column("interviews", "booking_page_id")
    for table in reversed(TABLES):
        op.drop_table(table)
