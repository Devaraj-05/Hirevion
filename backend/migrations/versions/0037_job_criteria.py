"""The job criteria profile (C8-35; ADR-0093).

- `job_skills`: each skill's kind (technical or soft), its weight within its category (1 to 5),
  whether it's a gate (`mandatory`), the least evidence it needs (`min_evidence`), the alternatives
  a recruiter accepts, the description's own words (`quote`), and where it came from (`origin`).
- `job_requirements`: a job's typed requirements (education, certification, experience, location,
  work authorisation, language, relocation, custom), each with its rule, whether it's a gate, and
  what happens when a resume fails it (`on_fail`) or says nothing about it (`if_absent`).
- `jobs`: the role's alternative titles, seniority and industry.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0037"
down_revision: str | Sequence[str] | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SKILL_KINDS = ("technical", "soft")
MIN_EVIDENCE = ("any", "project", "professional")
ORIGINS = ("jd", "recruiter")
REQUIREMENT_KINDS = (
    "education",
    "certification",
    "experience",
    "location",
    "work_authorization",
    "language",
    "relocation",
    "custom",
)
ON_FAIL = ("not_eligible", "review", "flag")
IF_ABSENT = ("review", "fail")
SENIORITY = ("intern", "junior", "mid", "senior", "lead", "principal", "manager", "executive")
NO_ITEMS = sa.text("'{}'::text[]")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column(
        "job_skills", sa.Column("kind", sa.Text(), server_default="technical", nullable=False)
    )
    op.add_column(
        "job_skills",
        sa.Column("weight", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "job_skills",
        sa.Column("mandatory", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "job_skills", sa.Column("min_evidence", sa.Text(), server_default="any", nullable=False)
    )
    op.add_column(
        "job_skills",
        sa.Column(
            "alternatives", postgresql.ARRAY(sa.Text()), server_default=NO_ITEMS, nullable=False
        ),
    )
    op.add_column("job_skills", sa.Column("quote", sa.Text(), nullable=True))
    op.add_column(
        "job_skills", sa.Column("origin", sa.Text(), server_default="recruiter", nullable=False)
    )
    op.create_check_constraint(op.f("ck_job_skills_kind"), "job_skills", _in("kind", SKILL_KINDS))
    op.create_check_constraint(op.f("ck_job_skills_weight"), "job_skills", "weight BETWEEN 1 AND 5")
    op.create_check_constraint(
        op.f("ck_job_skills_min_evidence"), "job_skills", _in("min_evidence", MIN_EVIDENCE)
    )
    op.create_check_constraint(op.f("ck_job_skills_origin"), "job_skills", _in("origin", ORIGINS))

    op.add_column(
        "jobs",
        sa.Column(
            "alternative_titles",
            postgresql.ARRAY(sa.Text()),
            server_default=NO_ITEMS,
            nullable=False,
        ),
    )
    op.add_column("jobs", sa.Column("seniority", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("industry", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_jobs_seniority"), "jobs", f"seniority IS NULL OR {_in('seniority', SENIORITY)}"
    )

    op.create_table(
        "job_requirements",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column(
            "rule",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("mandatory", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("on_fail", sa.Text(), server_default="not_eligible", nullable=False),
        sa.Column("if_absent", sa.Text(), server_default="review", nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("origin", sa.Text(), server_default="recruiter", nullable=False),
        sa.CheckConstraint(_in("kind", REQUIREMENT_KINDS), name=op.f("ck_job_requirements_kind")),
        sa.CheckConstraint(_in("on_fail", ON_FAIL), name=op.f("ck_job_requirements_on_fail")),
        sa.CheckConstraint(_in("if_absent", IF_ABSENT), name=op.f("ck_job_requirements_if_absent")),
        sa.CheckConstraint(_in("origin", ORIGINS), name=op.f("ck_job_requirements_origin")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_job_requirements_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "job_id"],
            ["jobs.organization_id", "jobs.id"],
            name=op.f("fk_job_requirements_organization_id_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("job_id", "position", name=op.f("pk_job_requirements")),
    )
    op.create_index(
        op.f("ix_job_requirements_organization_id"), "job_requirements", ["organization_id"]
    )
    for statement in tenant_policy_sql("job_requirements"):
        op.execute(statement)
    op.execute(grant_sql("job_requirements", ["SELECT", "INSERT", "DELETE"]))


def downgrade() -> None:
    op.drop_index(op.f("ix_job_requirements_organization_id"), table_name="job_requirements")
    op.drop_table("job_requirements")
    op.drop_constraint(op.f("ck_jobs_seniority"), "jobs", type_="check")
    for column in ("industry", "seniority", "alternative_titles"):
        op.drop_column("jobs", column)
    for name in ("origin", "min_evidence", "weight", "kind"):
        op.drop_constraint(op.f(f"ck_job_skills_{name}"), "job_skills", type_="check")
    for column in (
        "origin",
        "quote",
        "alternatives",
        "min_evidence",
        "mandatory",
        "weight",
        "kind",
    ):
        op.drop_column("job_skills", column)
