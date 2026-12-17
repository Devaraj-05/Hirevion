"""Scoring v2, ranking buckets and configuration scheme 2 (C8-39; ADR-0097).

- `screening_results` gains `scoring_version` (1 for results made before), the matching record
  (`criteria`), the `categories` with their scores, weights and contributions, `match_category`,
  the months, coverages and category scores the ranking sorts by, `warnings` and `versions`.
- `applications` gains `bucket`: eligible, review or not eligible, kept by the ranking.
- `screening_configs` gains `credits`, `thresholds` and `policies` and loses `knockouts` (inert
  since C8-37). Saved weights named the v1 factors, which no longer exist, so they are reset to
  the v2 defaults.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0041"
down_revision: str | Sequence[str] | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMPTY = sa.text("'{}'::jsonb")
NONE = sa.text("'[]'::jsonb")
CATEGORIES = ("strong", "good", "partial", "limited", "review")
BUCKETS = ("eligible", "review", "not_eligible")


def _jsonb(name: str, default: sa.TextClause | None = None) -> sa.Column[object]:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        server_default=default,
        nullable=default is None,
    )


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    results = "screening_results"
    op.add_column(
        results,
        sa.Column("scoring_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(results, _jsonb("criteria"))
    op.add_column(results, _jsonb("categories"))
    op.add_column(results, sa.Column("match_category", sa.Text(), nullable=True))
    for name in ("relevant_months", "total_months"):
        op.add_column(results, sa.Column(name, sa.Integer(), nullable=True))
    for name in (
        "evidence_coverage",
        "required_coverage",
        "must_have_score",
        "responsibilities_score",
    ):
        op.add_column(results, sa.Column(name, sa.Float(), nullable=True))
    op.add_column(results, _jsonb("warnings", NONE))
    op.add_column(results, _jsonb("versions", EMPTY))
    op.create_check_constraint(
        op.f("ck_screening_results_match_category"),
        results,
        f"match_category IS NULL OR {_in('match_category', CATEGORIES)}",
    )

    op.add_column("applications", sa.Column("bucket", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_applications_bucket"),
        "applications",
        f"bucket IS NULL OR {_in('bucket', BUCKETS)}",
    )

    configs = "screening_configs"
    for name in ("credits", "thresholds", "policies"):
        op.add_column(configs, _jsonb(name, EMPTY))
    op.drop_column(configs, "knockouts")
    op.execute(sa.text("UPDATE screening_configs SET weights = '{}'::jsonb"))


def downgrade() -> None:
    configs = "screening_configs"
    op.add_column(configs, _jsonb("knockouts", EMPTY))
    for name in ("policies", "thresholds", "credits"):
        op.drop_column(configs, name)
    op.execute(sa.text("UPDATE screening_configs SET weights = '{}'::jsonb"))

    op.drop_constraint(op.f("ck_applications_bucket"), "applications", type_="check")
    op.drop_column("applications", "bucket")

    results = "screening_results"
    op.drop_constraint(op.f("ck_screening_results_match_category"), results, type_="check")
    for name in (
        "versions",
        "warnings",
        "responsibilities_score",
        "must_have_score",
        "required_coverage",
        "evidence_coverage",
        "total_months",
        "relevant_months",
        "match_category",
        "categories",
        "criteria",
        "scoring_version",
    ):
        op.drop_column(results, name)
