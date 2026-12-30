"""Code answers are run and compared with accepted approaches (C9; ADR-0141, ADR-0142).

`coding_kits` holds what a coding question is judged with, found by the question's own words.
`coding_runs` holds every time a candidate's code was run, or couldn't be. It belongs to the
interview and goes with it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0060"
down_revision: str | Sequence[str] | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LANGUAGES = "'python', 'javascript', 'typescript', 'sql', 'java', 'csharp', 'cpp', 'go'"


def _now(name: str, how: str = "now()") -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text(how), nullable=False)


def upgrade() -> None:
    op.create_table(
        "coding_kits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("text_sha256", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("question", postgresql.JSONB(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.Text(), server_default="wanted", nullable=False),
        sa.Column("problems", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("edited_by", sa.Uuid(), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(
            "status IN ('wanted', 'checking', 'ready', 'needs_person')",
            name=op.f("ck_coding_kits_status"),
        ),
        sa.CheckConstraint(
            "text_sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_coding_kits_text_sha256")
        ),
        sa.CheckConstraint("version >= 0", name=op.f("ck_coding_kits_version")),
        sa.ForeignKeyConstraint(
            ["edited_by"],
            ["users.id"],
            name=op.f("fk_coding_kits_edited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_coding_kits_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coding_kits")),
        sa.UniqueConstraint(
            "organization_id",
            "text_sha256",
            name=op.f("uq_coding_kits_organization_id_text_sha256"),
        ),
    )
    op.create_table(
        "coding_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("code_sha256", sa.Text(), nullable=False),
        sa.Column("kit_version", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("passed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total", sa.Integer(), server_default="0", nullable=False),
        sa.Column("report", postgresql.JSONB(), server_default="{}", nullable=False),
        _now("created_at", "clock_timestamp()"),
        sa.CheckConstraint(
            "kind IN ('examples', 'tests', 'repaired')", name=op.f("ck_coding_runs_kind")
        ),
        sa.CheckConstraint(
            "status IN ('ran', 'compile_error', 'not_run')", name=op.f("ck_coding_runs_status")
        ),
        sa.CheckConstraint(f"language IN ({LANGUAGES})", name=op.f("ck_coding_runs_language")),
        sa.CheckConstraint("passed >= 0 AND passed <= total", name=op.f("ck_coding_runs_passed")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_coding_runs_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            name=op.f("fk_coding_runs_organization_id_interview_id_interviews"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "question_id"],
            ["interview_questions.organization_id", "interview_questions.id"],
            name=op.f("fk_coding_runs_organization_id_question_id_interview_questions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coding_runs")),
    )
    op.create_index(
        "ix_coding_runs_interview_id", "coding_runs", ["interview_id", "question_id", "created_at"]
    )
    for table in ("coding_kits", "coding_runs"):
        op.create_index(op.f(f"ix_{table}_organization_id"), table, ["organization_id"])
        for statement in tenant_policy_sql(table):
            op.execute(statement)
    op.execute(grant_sql("coding_kits", ["SELECT", "INSERT", "UPDATE"]))
    op.execute(grant_sql("coding_runs", ["SELECT", "INSERT"]))


def downgrade() -> None:
    op.drop_table("coding_runs")
    op.drop_table("coding_kits")
