"""Fair, reviewable interviews (C9, the 2026-12-22 product audit).

- **Coding languages:** Java, C#, C++ and Go join `coding_submissions`' check.
- **Question plans:** `edits` keeps every change a person made to a plan, and `approved_by`,
  `approved_at` and `approved_version` who approved which version of it.
- **`interviews.ended_reason`:** why an interview that was held ended. The engine only kept it in
  its checkpoint; interviews already over take it from there.
- **`candidate_questions`:** what a candidate asked that the interviewer couldn't answer, for the
  recruiter. Never deleted by the application.
- **`human_score_sheets`:** a person's blind scoring of an interview, open until submitted. An
  unsubmitted one can be taken back, so the application may delete it.
- **`evaluations.withheld_reason`:** why an evaluation gives no overall score. A check keeps the
  number out while there is one.
- **`organization_settings.coding`:** the languages the organisation allows.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0046"
down_revision: str | Sequence[str] | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_LANGUAGES = ("python", "javascript", "typescript", "sql")
LANGUAGES = (*OLD_LANGUAGES, "java", "csharp", "cpp", "go")
ENDED_REASONS = (
    "finished",
    "time_up",
    "candidate_ended",
    "candidate_unwell",
    "no_response",
    "left_early",
    "technical",
    "abandoned",
)
WITHHELD_REASONS = ("low_coverage", "required_skill_not_assessed", "too_few_answers")
QUESTION_STATUSES = ("open", "answered", "closed")
PLANS = "interview_question_plans"
QUESTIONS = "candidate_questions"
SHEETS = "human_score_sheets"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _id(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _when(name: str, *, nullable: bool = True) -> sa.Column[datetime]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)
        for name in ("created_at", "updated_at")
    ]


def _organization_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _interview_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "interview_id"],
        ["interviews.organization_id", "interviews.id"],
        name=op.f(f"fk_{table}_organization_id_interview_id_interviews"),
        ondelete="CASCADE",
    )


def _user_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        ["users.organization_id", "users.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_users"),
    )


def _tenant(table: str, privileges: list[str]) -> None:
    op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
    for statement in tenant_policy_sql(table):
        op.execute(statement)
    op.execute(grant_sql(table, privileges))


def _languages(languages: tuple[str, ...], *, check_existing: bool) -> None:
    name = op.f("ck_coding_submissions_language")
    op.drop_constraint(name, "coding_submissions", type_="check")
    op.create_check_constraint(
        name,
        "coding_submissions",
        _in("language", languages),
        postgresql_not_valid=not check_existing,
    )


def upgrade() -> None:
    _languages(LANGUAGES, check_existing=True)

    op.add_column(
        PLANS,
        sa.Column(
            "edits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(PLANS, _id("approved_by", nullable=True))
    op.add_column(PLANS, _when("approved_at"))
    op.add_column(PLANS, sa.Column("approved_version", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f(f"fk_{PLANS}_organization_id_approved_by_users"),
        PLANS,
        "users",
        ["organization_id", "approved_by"],
        ["organization_id", "id"],
    )
    op.create_check_constraint(
        op.f(f"ck_{PLANS}_approval"),
        PLANS,
        "num_nonnulls(approved_by, approved_at, approved_version) IN (0, 3)",
    )
    op.create_check_constraint(op.f(f"ck_{PLANS}_edits"), PLANS, "jsonb_typeof(edits) = 'array'")

    op.add_column("interviews", sa.Column("ended_reason", sa.Text(), nullable=True))
    op.execute("UPDATE interviews SET ended_reason = 'abandoned' WHERE status = 'abandoned'")
    op.execute(
        sa.text(
            "UPDATE interviews SET ended_reason = s.state->>'ended_reason' "
            "FROM interview_sessions s WHERE s.interview_id = interviews.id "
            "AND interviews.status IN ('completed', 'evaluating', 'evaluated') "
            "AND s.state->>'ended_reason' = ANY(:reasons)"
        ).bindparams(
            sa.bindparam("reasons", list(ENDED_REASONS), type_=postgresql.ARRAY(sa.Text()))
        )
    )
    op.create_check_constraint(
        op.f("ck_interviews_ended_reason"),
        "interviews",
        f"ended_reason IS NULL OR {_in('ended_reason', ENDED_REASONS)}",
    )

    op.create_table(
        QUESTIONS,
        _id("id"),
        _id("organization_id"),
        _id("interview_id"),
        sa.Column("text", sa.Text(), nullable=False),
        _when("asked_at", nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        _id("handled_by", nullable=True),
        _when("handled_at"),
        *_timestamps(),
        sa.CheckConstraint("length(btrim(text)) > 0", name=op.f(f"ck_{QUESTIONS}_text")),
        sa.CheckConstraint(_in("status", QUESTION_STATUSES), name=op.f(f"ck_{QUESTIONS}_status")),
        sa.CheckConstraint(
            "num_nonnulls(handled_by, handled_at) = CASE WHEN status = 'open' THEN 0 ELSE 2 END",
            name=op.f(f"ck_{QUESTIONS}_handled"),
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR length(btrim(coalesce(answer, ''))) > 0",
            name=op.f(f"ck_{QUESTIONS}_answer"),
        ),
        _organization_fk(QUESTIONS),
        _interview_fk(QUESTIONS),
        _user_fk(QUESTIONS, "handled_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{QUESTIONS}")),
    )
    op.create_index(f"ix_{QUESTIONS}_interview_id", QUESTIONS, ["interview_id", "asked_at"])
    _tenant(QUESTIONS, ["SELECT", "INSERT", "UPDATE"])

    op.create_table(
        SHEETS,
        _id("id"),
        _id("organization_id"),
        _id("interview_id"),
        _id("reviewer_id"),
        _id("requested_by", nullable=True),
        _when("submitted_at"),
        *_timestamps(),
        _organization_fk(SHEETS),
        _interview_fk(SHEETS),
        _user_fk(SHEETS, "reviewer_id"),
        _user_fk(SHEETS, "requested_by"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{SHEETS}")),
        sa.UniqueConstraint(
            "interview_id", "reviewer_id", name=op.f(f"uq_{SHEETS}_interview_id_reviewer_id")
        ),
    )
    op.create_index(f"ix_{SHEETS}_reviewer_id", SHEETS, ["reviewer_id"])
    _tenant(SHEETS, ["SELECT", "INSERT", "UPDATE", "DELETE"])

    op.add_column("evaluations", sa.Column("withheld_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_evaluations_withheld_reason"),
        "evaluations",
        f"withheld_reason IS NULL OR {_in('withheld_reason', WITHHELD_REASONS)}",
    )
    op.create_check_constraint(
        op.f("ck_evaluations_withheld"),
        "evaluations",
        "withheld_reason IS NULL OR overall_score IS NULL",
    )

    op.add_column(
        "organization_settings",
        sa.Column(
            "coding",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("organization_settings", "coding")
    op.drop_constraint(op.f("ck_evaluations_withheld"), "evaluations", type_="check")
    op.drop_constraint(op.f("ck_evaluations_withheld_reason"), "evaluations", type_="check")
    op.drop_column("evaluations", "withheld_reason")
    op.drop_table(SHEETS)
    op.drop_table(QUESTIONS)
    op.drop_constraint(op.f("ck_interviews_ended_reason"), "interviews", type_="check")
    op.drop_column("interviews", "ended_reason")
    op.drop_constraint(op.f(f"ck_{PLANS}_edits"), PLANS, type_="check")
    op.drop_constraint(op.f(f"ck_{PLANS}_approval"), PLANS, type_="check")
    op.drop_constraint(
        op.f(f"fk_{PLANS}_organization_id_approved_by_users"), PLANS, type_="foreignkey"
    )
    for column in ("approved_version", "approved_at", "approved_by", "edits"):
        op.drop_column(PLANS, column)
    # The code candidates wrote in the newer languages stays; only new rows are checked.
    _languages(OLD_LANGUAGES, check_existing=False)
