"""The language an interview is held in (ADR-0161).

A template says which language its interviews are held in and whether the candidate may ask for
another one before it starts. The interview's own language is its `locale`, which is there already.
A prepared plan keeps the translations of the questions that people wrote.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0066"
down_revision: str | Sequence[str] | None = "0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "interview_template_versions",
        sa.Column("language", sa.Text(), server_default="en", nullable=False),
    )
    op.add_column(
        "interview_template_versions",
        sa.Column("language_choice", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_interview_template_versions_language"),
        "interview_template_versions",
        "language ~ '^[a-z]{2,3}$'",
    )
    op.add_column(
        "interview_question_plans",
        sa.Column(
            "translations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("interview_question_plans", "translations")
    op.drop_constraint(
        op.f("ck_interview_template_versions_language"), "interview_template_versions"
    )
    op.drop_column("interview_template_versions", "language_choice")
    op.drop_column("interview_template_versions", "language")
